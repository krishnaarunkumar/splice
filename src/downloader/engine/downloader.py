"""One download from the link to the finished file."""

import asyncio
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager, suppress
from dataclasses import dataclass, replace
from pathlib import Path

from downloader.engine.checkpoint import Checkpoint
from downloader.engine.local import Disk
from downloader.engine.member import Member, NetworkStatus
from downloader.engine.models import (
    DownloadError,
    FileVersion,
    Limits,
    Piece,
)
from downloader.engine.network import PieceJob
from downloader.engine.pieces import PieceBoard, choose_piece_size, split_file
from downloader.engine.states import DownloadState, can_change
from downloader.engine.storage import (
    PartFile,
    move_to_reserved,
    open_part_file,
    reserve_name,
    set_size,
    sync_folder,
    sync_part,
    verify_checksum,
)
from downloader.engine.supervisor import Supervisor
from downloader.engine.tasks import finish_first
from downloader.engine.whole import WholeDownload
from downloader.netif.models import NetworkInterface
from downloader.netif.source import (
    NetworkSource,
    Platform,
    SystemCommandError,
    UnsupportedKernelError,
)
from downloader.probe.checker import check_link
from downloader.probe.models import (
    LinkReport,
    LinkResult,
    NetworkCheck,
    Outcome,
    SingleReason,
)
from downloader.store.downloads import DownloadStore
from downloader.store.migrations import StoreError
from downloader.store.models import DownloadRecord, PartRecord

_DOWNLOADABLE = {LinkResult.READY_MULTI, LinkResult.SINGLE_NETWORK}


class LinkRefusedError(DownloadError):
    """The link check found no file to download."""

    def __init__(self, report: LinkReport) -> None:
        super().__init__(f"{report.explanation} {report.next_step}")


@dataclass(frozen=True, slots=True)
class DownloadResult:
    path: Path
    size: int
    bytes_used: int


@dataclass(frozen=True, slots=True)
class NetworkProgress:
    name: str
    type: str
    status: NetworkStatus
    note: str | None
    speed: float
    bytes_used: int
    pieces: int
    saved_bytes: int
    extra_bytes: int
    average_speed: float


@dataclass(frozen=True, slots=True)
class Progress:
    done_bytes: int
    # None if the server did not say.
    total_bytes: int | None
    networks: tuple[NetworkProgress, ...]


class ChosenNetworks:
    """Hides every network that the user did not choose."""

    def __init__(self, source: NetworkSource, names: tuple[str, ...]) -> None:
        self._source = source
        self._names = names

    async def list_interfaces(self) -> list[NetworkInterface]:
        found = await self._source.list_interfaces()
        return [interface for interface in found if interface.name in self._names]


def _only(platform: Platform, names: tuple[str, ...]) -> Platform:
    return replace(
        platform, network_source=ChosenNetworks(platform.network_source, names)
    )


def _has_ranges(check: NetworkCheck) -> bool:
    reply = check.reply
    return reply.outcome is Outcome.RANGES and bool(reply.file and reply.file.size)


def _failure_text(error: Exception) -> str:
    """Only our own errors are sure to hold no address."""
    if isinstance(error, DownloadError | SystemCommandError | UnsupportedKernelError):
        return str(error)
    return f"Unexpected error: {type(error).__name__}"


class Download:
    def __init__(
        self,
        platform: Platform,
        record: DownloadRecord,
        store: DownloadStore,
        disk: Disk,
        *,
        limits: Limits | None = None,
        tell: Callable[[str], None] = lambda _: None,
    ) -> None:
        self._platform = platform
        self._id = record.id
        self._request = record.request
        self._store = store
        self._disk = disk
        self._limits = limits or Limits()
        self._tell = tell
        self._members: dict[str, Member] = {}
        self._total: int | None = None
        self._count_done: Callable[[], int] = lambda: 0
        # The part file, for as long as it is one.
        self.unfinished: Path | None = None

    def progress(self) -> Progress:
        return Progress(
            self._count_done(),
            self._total,
            tuple(
                NetworkProgress(
                    member.name,
                    member.type,
                    member.status,
                    member.note,
                    member.stats.speed.read(),
                    member.stats.bytes_used,
                    member.stats.pieces,
                    member.stats.saved_bytes,
                    member.stats.extra_bytes,
                    member.average_speed(),
                )
                for member in self._members.values()
            ),
        )

    async def run(self) -> DownloadResult:
        """Whatever happens, the record says at the end how it went."""
        try:
            return await self._run_with_one_reason()
        except asyncio.CancelledError:
            await self._stopped(DownloadState.PAUSED)
            raise
        except Exception as error:
            await self._stopped(DownloadState.FAILED, _failure_text(error))
            raise

    async def _stopped(self, state: DownloadState, error: str | None = None) -> None:
        async def change() -> None:
            # A cancellation during the very last step finds a completed download.
            if can_change((await self._store.get(self._id)).state, state):
                await self._store.change_state(self._id, state, error)

        # A broken database must not hide the first problem.
        with suppress(StoreError):
            await finish_first(asyncio.create_task(change()))

    async def _run_with_one_reason(self) -> DownloadResult:
        try:
            return await self._run()
        except BaseExceptionGroup as group:
            # TaskGroups wrap errors. The user needs one clear reason.
            ours, others = group.split(DownloadError)
            if ours is None or others is not None:
                raise
            error: BaseException = ours
            while isinstance(error, BaseExceptionGroup):
                error = error.exceptions[0]
            raise error from None

    async def _run(self) -> DownloadResult:
        await self._store.change_state(self._id, DownloadState.CHECKING)
        request = self._request
        if request.networks is not None:
            self._platform = _only(self._platform, request.networks)
            await self._report_missing(request.networks)
        report = await check_link(self._platform, request.url)
        if report.result not in _DOWNLOADABLE or report.url is None:
            raise LinkRefusedError(report)
        await self._store.change_state(self._id, DownloadState.DOWNLOADING)
        if report.warning:
            self._tell(f"Warning: {report.warning}")
        for check in report.checks:
            self._members[check.interface_name] = Member(
                check.interface_name, check.network_type
            )

        checks = [check for check in report.checks if _has_ranges(check)]
        if checks:
            path = await self._in_pieces(report, report.url, checks)
        else:
            path = await self._in_one_go(report, report.url)
        used = sum(member.stats.bytes_used for member in self._members.values())
        return DownloadResult(path, self._count_done(), used)

    async def _report_missing(self, names: tuple[str, ...]) -> None:
        found = {
            interface.name
            for interface in await self._platform.network_source.list_interfaces()
        }
        missing = ", ".join(name for name in names if name not in found)
        if missing and not found:
            raise DownloadError(
                f"Not connected: {missing}. Run `splice networks` to see the names."
            )
        if missing:
            self._tell(f"Not connected now, but may join later: {missing}")

    async def _in_pieces(
        self, report: LinkReport, url: str, checks: list[NetworkCheck]
    ) -> Path:
        first = checks[0].reply.file
        assert first is not None
        assert first.size is not None
        size = self._total = first.size
        platform = self._platform
        if report.reason is SingleReason.FILE_DIFFERS:
            name = checks[0].interface_name
            self._tell(f"{report.explanation} Using only {name}.")
            platform = _only(platform, (name,))
            self._members = {name: self._members[name]}
        elif (chosen := self._request.networks) and len(chosen) == 1:
            # Others may be connected, so do not say that this is the only one.
            self._tell(f"Using only {chosen[0]}, as you chose.")
        elif report.reason is not None:
            self._tell(report.explanation)

        connections = self._request.connections
        piece_size = choose_piece_size(size, connections * len(checks))
        board = PieceBoard(split_file(size, piece_size), self._limits, self._working)
        self._count_done = lambda: board.done_bytes
        version = FileVersion.of(first)
        async with self._open_part(first.name, version, piece_size) as part:
            await finish_first(
                asyncio.create_task(asyncio.to_thread(set_size, part, size))
            )
            checkpoint = self._checkpoint(part, board.finish)
            async with checkpoint.running():
                await Supervisor(
                    platform,
                    url,
                    version,
                    PieceJob(board, part, checkpoint, connections, self._limits),
                    self._members,
                    {check.interface_name: check.reply for check in report.checks},
                ).run()
            return await self._complete(part)

    def _open_part(
        self, name: str, version: FileVersion, piece_size: int | None
    ) -> AbstractAsyncContextManager[PartFile]:
        async def remember(part: PartFile) -> None:
            self.unfinished = part.path
            await self._store.set_part(
                self._id,
                PartRecord(
                    part.path, part.inode, part.wanted_name, version, piece_size
                ),
            )

        return open_part_file(
            self._request.folder, name, version.size, self._disk, remember
        )

    def _checkpoint(
        self, part: PartFile, on_saved: Callable[[Piece], None] = lambda _: None
    ) -> Checkpoint:
        return Checkpoint(
            self._store,
            self._id,
            part,
            self._disk,
            self._members,
            self._limits,
            on_saved,
        )

    def _working(self) -> set[str]:
        return {name for name, member in self._members.items() if member.is_working()}

    async def _in_one_go(self, report: LinkReport, url: str) -> Path:
        checks = [
            check
            for check in report.checks
            if check.reply.file is not None
            and check.reply.outcome
            in (Outcome.NO_RANGES, Outcome.RANGES, Outcome.WRONG_CONTENT_RANGE)
        ]
        first = checks[0].reply.file
        assert first is not None
        self._total = first.size
        self._members = {
            check.interface_name: self._members[check.interface_name]
            for check in checks
        }
        self._tell(
            f"{report.explanation} Downloading it normally over one network: "
            f"{checks[0].interface_name}."
        )
        if first.size is None:
            self._tell(
                "The server does not say how large the file is, so Splice cannot "
                "check that it is complete."
            )
        version = FileVersion.of(first)
        async with self._open_part(first.name, version, None) as part:
            checkpoint = self._checkpoint(part)
            whole = WholeDownload(
                self._platform,
                url,
                checks,
                self._members,
                part,
                checkpoint,
                self._limits,
            )
            self._count_done = lambda: whole.done_bytes
            async with checkpoint.running():
                await whole.run()
            return await self._complete(part)

    async def _complete(self, part: PartFile) -> Path:
        if self._request.checksum is not None:
            await self._store.change_state(self._id, DownloadState.VERIFYING)
            self._tell("Verifying the checksum...")
            await verify_checksum(part, self._request.checksum)
        # If we are cancelled during this last step, the complete file stays.
        return await finish_first(asyncio.create_task(self._publish(part)))

    async def _publish(self, part: PartFile) -> Path:
        """Each step is safe on disk before the next one relies on it."""
        await asyncio.to_thread(sync_part, part, self._disk)
        target = await asyncio.to_thread(reserve_name, part)
        try:
            # Recorded first: after a power cut, this says where the file went.
            await self._store.set_final_path(self._id, target)
            await asyncio.to_thread(move_to_reserved, part, target)
        except DownloadError:
            # Only our own empty file. The download is still in the part file.
            await asyncio.to_thread(target.unlink, missing_ok=True)
            raise
        self.unfinished = None
        await asyncio.to_thread(sync_folder, target.parent, self._disk)
        await self._store.complete(self._id)
        return target
