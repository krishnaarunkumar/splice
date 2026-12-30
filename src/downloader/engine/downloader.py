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
from downloader.engine.resume import (
    Existing,
    ResumeOptions,
    ResumeRefusedError,
    choose_matching,
    was_moved,
)
from downloader.engine.states import DownloadState, can_change
from downloader.engine.storage import (
    PartCheck,
    PartFile,
    create_part_file,
    delete_part,
    move_to_reserved,
    open_part_file,
    remove_placeholder,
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
from downloader.probe.headers import clean
from downloader.probe.models import (
    LinkReport,
    NetworkCheck,
    Outcome,
    Retry,
    SingleReason,
)
from downloader.probe.verdict import DOWNLOADABLE, downgrade_warning, failed_networks
from downloader.store.downloads import DownloadStore
from downloader.store.migrations import StoreError
from downloader.store.models import DownloadRecord, PartRecord


class LinkRefusedError(DownloadError):
    """The link check found no file to download."""

    def __init__(self, report: LinkReport) -> None:
        super().__init__(f"{report.explanation} {report.next_step}")


@dataclass(frozen=True, slots=True)
class DownloadResult:
    path: Path
    size: int
    # Including earlier runs of the same download.
    bytes_used: int
    # The part of the file that an earlier run had already saved.
    earlier_bytes: int = 0
    # The algorithm of the checksum that was right. None if there was none.
    verified: str | None = None
    downgraded: bool = False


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
    # How much the checksum has read. None if it is not running.
    verified_bytes: int | None = None


class ChosenNetworks:
    """Hides every network that the user did not choose."""

    def __init__(self, source: NetworkSource, names: tuple[str, ...]) -> None:
        self._source = source
        self._names = names

    async def list_interfaces(self) -> list[NetworkInterface]:
        found = await self._source.list_interfaces()
        return [interface for interface in found if interface.name in self._names]


def only_networks(platform: Platform, names: tuple[str, ...]) -> Platform:
    return replace(
        platform, network_source=ChosenNetworks(platform.network_source, names)
    )


def is_downloadable(report: LinkReport) -> bool:
    return report.result in DOWNLOADABLE


def has_ranges(check: NetworkCheck) -> bool:
    reply = check.reply
    return reply.outcome is Outcome.RANGES and bool(reply.file and reply.file.size)


def retry_text(retry: Retry) -> str:
    return f"{retry.interface_name}: {retry.note}..."


def failed_networks_text(report: LinkReport) -> str:
    failed = failed_networks(report)
    return "\n".join(["These networks did not work:", *failed]) if failed else ""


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
        options: ResumeOptions | None = None,
        limits: Limits | None = None,
        tell: Callable[[str], None] = lambda _: None,
    ) -> None:
        self._platform = platform
        self._id = record.id
        self._record = record
        self._options = options or ResumeOptions()
        # Set if an earlier run left something that may be continued.
        self._existing: Existing | None = None
        self._waiting = False
        self._downgraded = False
        self._verified_bytes: int | None = None
        self._task: asyncio.Task[object] | None = None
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
            self._verified_bytes,
        )

    async def run(self) -> DownloadResult:
        """Whatever happens, the record says at the end how it went."""
        self._task = asyncio.current_task()
        try:
            return await self._run_with_one_reason()
        except asyncio.CancelledError:
            await self._stopped(DownloadState.PAUSED)
            raise
        except ResumeRefusedError as error:
            # Nothing is lost. The user has to choose, so this is no failure.
            await self._stopped(DownloadState.PAUSED, str(error))
            raise
        except Exception as error:
            await self._stopped(DownloadState.FAILED, _failure_text(error))
            raise

    def pause(self) -> None:
        """Stop run(), which then raises CancelledError. Finished pieces are saved."""
        if self._task is not None:
            self._task.cancel()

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
        await self._restore()
        if path := await self._finish_without_network():
            return self._result(path)
        request = self._request
        if request.networks is not None:
            self._platform = only_networks(self._platform, request.networks)
            await self._report_missing(request.networks)
        await self._wait_for_network()
        report = await check_link(
            self._platform,
            request.url,
            limits=self._limits.link_check,
            on_retry=lambda retry: self._tell(f"  {retry_text(retry)}"),
        )
        if report.downgraded:
            self._warn_of_downgrade()
        if failed := failed_networks_text(report):
            self._tell(failed)
        if not is_downloadable(report) or report.url is None:
            raise LinkRefusedError(report)
        checks = [check for check in report.checks if has_ranges(check)]
        if self._existing is not None:
            checks = self._still_the_same(self._existing, checks)
        await self._store.change_state(self._id, DownloadState.DOWNLOADING)
        if report.warning:
            self._tell(f"Warning: {report.warning}")
        for check in report.checks:
            self._members.setdefault(
                check.interface_name, Member(check.interface_name, check.network_type)
            )

        if checks:
            path = await self._in_pieces(report, report.url, checks)
        else:
            path = await self._in_one_go(report, report.url)
        return self._result(path)

    def _warn_of_downgrade(self) -> None:
        """Once is enough, although every network and every new address reports it."""
        if not self._downgraded:
            self._downgraded = True
            known = self._request.checksum is not None
            self._tell(f"Warning: {downgrade_warning(has_checksum=known)}")

    def _result(self, path: Path) -> DownloadResult:
        used = sum(member.stats.bytes_used for member in self._members.values())
        earlier = self._existing.done_bytes if self._existing else 0
        # With a checksum, a file never gets its final name before it was right.
        checksum = self._request.checksum
        return DownloadResult(
            path,
            self._count_done(),
            used,
            earlier,
            checksum.algorithm if checksum else None,
            self._downgraded,
        )

    async def _restore(self) -> None:
        """Load what earlier runs did, and check the part file before anything else."""
        for usage in await self._store.usage(self._id):
            if self._options.restart:
                # Their pieces will not be in the new file.
                usage = replace(usage, saved_bytes=0, pieces=0)
            member = self._members.setdefault(
                usage.network, Member(usage.network, usage.type)
            )
            member.status = NetworkStatus.DISCONNECTED
            member.restore(usage)
        part = self._record.part
        if part is None or self._options.restart:
            return
        pieces = await self._store.completed_pieces(self._id)
        existing = self._existing = Existing(self._id, part, frozenset(pieces))
        self._total = part.version.size
        done = existing.done_bytes
        self._count_done = lambda: done

    async def _finish_without_network(self) -> Path | None:
        """If every byte is there, only the last steps are left."""
        existing, final_path = self._existing, self._record.final_path
        if existing is None:
            return None
        moved = final_path is not None and await asyncio.to_thread(
            was_moved, existing.part, final_path
        )
        if final_path is not None and moved:
            await self._store.change_state(self._id, DownloadState.DOWNLOADING)
            self._count_done = lambda: existing.part.version.size or 0
            await asyncio.to_thread(sync_folder, final_path.parent, self._disk)
            await self._store.complete(self._id)
            return final_path
        async with self._reopen(existing, record_inode=False) as part:
            # --same-file promises that the server is asked too.
            if not existing.is_whole or self._options.same_file:
                return None
            await self._store.change_state(self._id, DownloadState.DOWNLOADING)
            return await self._complete(part)

    def _still_the_same(
        self, existing: Existing, checks: list[NetworkCheck]
    ) -> list[NetworkCheck]:
        checksum = self._request.checksum
        same_file = self._options.same_file
        same, warning = choose_matching(existing, checks, checksum, same_file=same_file)
        if warning:
            self._tell(f"Warning: {warning}")
        if same_file and checksum is None:
            self._tell(
                "Warning: no checksum was given, so Splice cannot verify that the "
                "final file is right."
            )
        self._tell(
            f"Continuing: {existing.done_bytes:,} of {existing.part.version.size:,} "
            "bytes are already there."
        )
        return same

    async def _wait_for_network(self) -> None:
        source = self._platform.network_source
        while not await source.list_interfaces():
            await self._set_waiting(True)
            await asyncio.sleep(self._limits.poll_seconds)
        if self._waiting:
            self._waiting = False
            await self._store.change_state(self._id, DownloadState.CHECKING)

    async def _set_waiting(self, waiting: bool) -> None:
        if waiting == self._waiting:
            return
        self._waiting = waiting
        if waiting:
            self._tell("No network is connected. Waiting for one; Ctrl+C pauses.")
            await self._store.change_state(self._id, DownloadState.WAITING_FOR_NETWORK)
        else:
            self._tell("A network is back.")
            await self._store.change_state(self._id, DownloadState.DOWNLOADING)

    async def _report_missing(self, names: tuple[str, ...]) -> None:
        found = {
            interface.name
            for interface in await self._platform.network_source.list_interfaces()
        }
        missing = ", ".join(name for name in names if name not in found)
        # An earlier run used these names, so then they are right and can come back.
        if missing and not found and self._existing is None:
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
        existing = self._existing
        # Compare every later reply with the version that the file was started with.
        version = existing.part.version if existing else FileVersion.of(first)
        assert version.size is not None
        size = self._total = version.size
        platform = self._platform
        if report.reason is SingleReason.FILE_DIFFERS:
            name = checks[0].interface_name
            self._tell(f"{report.explanation} Using only {name}.")
            platform = only_networks(platform, (name,))
            self._members = {name: self._members[name]}
        elif (chosen := self._request.networks) and len(chosen) == 1:
            # Others may be connected, so do not say that this is the only one.
            self._tell(f"Using only {chosen[0]}, as you chose.")
        elif report.reason is not None and not any(
            check.unfinished for check in report.checks
        ):
            self._tell(report.explanation)

        connections = self._request.connections
        piece_size = existing.part.piece_size if existing else None
        # The recorded piece numbers only fit the old piece size.
        piece_size = piece_size or choose_piece_size(size, connections * len(checks))
        board = PieceBoard(
            split_file(size, piece_size),
            self._limits,
            self._working,
            existing.pieces if existing else (),
        )
        self._count_done = lambda: board.done_bytes
        await self._delete_old_part()
        async with (
            self._reopen(existing, record_inode=True)
            if existing
            else self._open_part(first.name, version, piece_size)
        ) as part:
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
                    {
                        check.interface_name: check.reply
                        for check in report.checks
                        # The others are asked again at once.
                        if not check.unfinished
                    },
                    self._set_waiting,
                    self._warn_of_downgrade,
                ).run()
            # The last piece can be saved just after the last network was lost.
            await self._set_waiting(False)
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
            lambda: create_part_file(self._request.folder, name, version.size),
            self._disk,
            remember,
        )

    def _reopen(
        self, existing: Existing, *, record_inode: bool
    ) -> AbstractAsyncContextManager[PartFile]:
        async def remember(part: PartFile) -> None:
            self.unfinished = part.path
            # Only after the server was checked as well. Otherwise a refused
            # --same-file would still count as a confirmation next time.
            if record_inode and part.inode != existing.part.inode:
                await self._store.set_part_inode(self._id, part.inode)

        return open_part_file(
            lambda: existing.open(same_file=self._options.same_file),
            self._disk,
            remember,
        )

    async def _delete_old_part(self) -> None:
        """Only after --restart, and only now that the link works again.

        A kill after this leaves a record without a file, which resume explains.
        """
        old = self._record.part
        if old is None or not self._options.restart:
            return
        if self._record.final_path is not None:
            await asyncio.to_thread(remove_placeholder, self._record.final_path)
        agreed = self._options.delete_replaced
        found = await asyncio.to_thread(
            delete_part, old.path, old.inode, even_if_replaced=agreed
        )
        if found is PartCheck.REPLACED and not agreed:
            self._tell(f"Kept, because it may be another file: {clean(str(old.path))}")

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
        await self._delete_old_part()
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
                self._warn_of_downgrade,
            )
            self._count_done = lambda: whole.done_bytes
            async with checkpoint.running():
                await whole.run()
            return await self._complete(part)

    async def _complete(self, part: PartFile) -> Path:
        if self._request.checksum is not None:
            await self._store.change_state(self._id, DownloadState.VERIFYING)
            self._show_verified(0)
            try:
                await verify_checksum(part, self._request.checksum, self._show_verified)
            finally:
                self._verified_bytes = None
        # If we are cancelled during this last step, the complete file stays.
        return await finish_first(asyncio.create_task(self._publish(part)))

    def _show_verified(self, count: int) -> None:
        self._verified_bytes = count

    async def _publish(self, part: PartFile) -> Path:
        """Each step is safe on disk before the next one relies on it."""
        await asyncio.to_thread(sync_part, part, self._disk)
        if self._existing and self._record.final_path is not None:
            await asyncio.to_thread(remove_placeholder, self._record.final_path)
        target = await asyncio.to_thread(reserve_name, part)
        try:
            # Recorded first: after a power cut, this says where the file went.
            await self._store.set_final_path(self._id, target)
            await asyncio.to_thread(move_to_reserved, part, target)
        except DownloadError:
            # Only our own empty file. The download is still in the part file.
            await asyncio.to_thread(target.unlink, missing_ok=True)
            with suppress(StoreError):
                await self._store.set_final_path(self._id, None)
            raise
        self.unfinished = None
        await asyncio.to_thread(sync_folder, target.parent, self._disk)
        await self._store.complete(self._id)
        return target
