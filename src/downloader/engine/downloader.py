"""One download from the link to the finished file."""

import asyncio
from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager, suppress
from dataclasses import dataclass, replace
from pathlib import Path

from downloader.engine.checkpoint import Checkpoint
from downloader.engine.local import Disk
from downloader.engine.member import Member, Members, NetworkStatus
from downloader.engine.models import (
    DownloadError,
    ErrorCode,
    FileVersion,
    Limits,
    Piece,
)
from downloader.engine.network import PieceJob
from downloader.engine.pieces import (
    PieceBoard,
    PieceMap,
    choose_piece_size,
    split_file,
)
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
    find_free_name,
    move_to_free_name,
    open_part_file,
    read_fingerprint,
    remove_second_name,
    set_size,
    sync_folder,
    sync_part,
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
    LinkResult,
    NetworkCheck,
    Outcome,
    Retry,
    SingleReason,
)
from downloader.probe.verdict import DOWNLOADABLE, downgrade_warning, failed_networks
from downloader.store.downloads import DownloadStore
from downloader.store.migrations import StoreError
from downloader.store.models import DownloadRecord, PartRecord, Seat


class LinkRefusedError(DownloadError):
    """The link check found no file to download."""

    code = ErrorCode.LINK_REFUSED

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
    # The number and the readable name of the phone, Wi-Fi or adapter.
    id: int
    label: str
    # Its interface, such as wlan0.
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
    # False if only its interface name is known, such as in old records.
    recognised: bool = True
    # Its number and colour in this download. None if it never joined.
    seat: Seat | None = None


@dataclass(frozen=True, slots=True)
class Progress:
    done_bytes: int
    # None if the server did not say.
    total_bytes: int | None
    networks: tuple[NetworkProgress, ...]
    # How much of the finished file was read again. None if that is not running.
    verified_bytes: int | None = None
    # Is there a checksum to compare? Otherwise it is read only for its fingerprint.
    has_checksum: bool = False


def progress_of(member: Member) -> NetworkProgress:
    stats, network = member.stats, member.network
    return NetworkProgress(
        network.id,
        network.identity.label,
        network.name,
        network.type,
        member.status,
        member.note,
        stats.speed.read(),
        stats.bytes_used,
        stats.pieces,
        stats.saved_bytes,
        stats.extra_bytes,
        member.average_speed(),
        network.identity.recognised,
        member.seat,
    )


async def restore_members(store: DownloadStore, record: DownloadRecord) -> Members:
    """The networks of all earlier runs, with what each one did."""
    members = Members(store.networks, record.id)
    await members.restore(await store.usage(record.id))
    return members


async def saved_progress(store: DownloadStore, record: DownloadRecord) -> Progress:
    """The progress of a download that is not running here."""
    members = (await restore_members(store, record)).all
    return Progress(
        sum(member.stats.saved_bytes for member in members),
        record.part.version.size if record.part else None,
        tuple(progress_of(member) for member in members),
    )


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


def _explain(error: Exception) -> tuple[str, ErrorCode]:
    """Only our own errors are sure to hold no address."""
    if isinstance(error, DownloadError):
        return str(error), error.code
    if isinstance(error, SystemCommandError | UnsupportedKernelError):
        return str(error), ErrorCode.SYSTEM
    return f"Unexpected error: {type(error).__name__}", ErrorCode.UNEXPECTED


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
        self._members = Members(store.networks, record.id)
        self._board: PieceBoard | None = None
        self._piece_size: int | None = None
        self._total: int | None = None
        self._count_done: Callable[[], int] = lambda: 0
        # The part file, for as long as it is one.
        self.unfinished: Path | None = None

    def progress(self) -> Progress:
        return Progress(
            self._count_done(),
            self._total,
            tuple(progress_of(member) for member in self._members.all),
            self._verified_bytes,
            self._request.checksum is not None,
        )

    def piece_map(self) -> PieceMap:
        """Empty if the file is not downloaded in pieces, or not yet."""
        if (board := self._board) is not None:
            return PieceMap(board.show(), self._piece_size, board.fetching())
        return self._existing.show() if self._existing else PieceMap()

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
            await self._stopped(DownloadState.PAUSED, str(error), error.code)
            raise
        except Exception as error:
            await self._stopped(DownloadState.FAILED, *_explain(error))
            raise

    def pause(self) -> None:
        """Stop run(), which then raises CancelledError. Finished pieces are saved."""
        if self._task is not None:
            self._task.cancel()

    async def _stopped(
        self,
        state: DownloadState,
        error: str | None = None,
        code: ErrorCode | None = None,
    ) -> None:
        async def change() -> None:
            # A cancellation during the very last step finds a completed download.
            if can_change((await self._store.get(self._id)).state, state):
                await self._store.change_state(self._id, state, error, code)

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
        # First, so that progress() never shows a running download without its past.
        await self._restore()
        await self._store.change_state(self._id, DownloadState.CHECKING)
        if path := await self._finish_without_network():
            return self._result(path)
        request = self._request
        if request.networks is not None:
            self._platform = only_networks(self._platform, request.networks)
            await self._report_missing(request.networks)
        report = await self._check_link()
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
        # Before the download, so that networks that failed are shown too.
        found: list[Member] = []
        for check in report.checks:
            found.append(await self._members.find(check.interface, found))

        if checks:
            path = await self._in_pieces(report, report.url, checks, found)
        else:
            path = await self._in_one_go(report, report.url, found)
        return self._result(path)

    async def _check_link(self) -> LinkReport:
        while True:
            await self._wait_for_network()
            report = await check_link(
                self._platform,
                self._request.url,
                limits=self._limits.link_check,
                on_retry=lambda retry: self._tell(f"  {retry_text(retry)}"),
            )
            # The last network may have gone after the wait. That is no failure.
            if report.checks or report.result is not LinkResult.UNREACHABLE:
                return report

    def _warn_of_downgrade(self) -> None:
        """Once is enough, although every network and every new address reports it."""
        if not self._downgraded:
            self._downgraded = True
            known = self._request.checksum is not None
            self._tell(f"Warning: {downgrade_warning(has_checksum=known)}")

    def _result(self, path: Path) -> DownloadResult:
        used = sum(member.stats.bytes_used for member in self._members.all)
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
        self._members = await restore_members(self._store, self._record)
        if self._options.restart:
            for member in self._members.all:
                # Their pieces will not be in the new file.
                member.stats.saved_bytes = member.stats.pieces = 0
        part = self._record.part
        if part is None or self._options.restart:
            return
        pieces = await self._store.completed_pieces(self._id)
        existing = self._existing = Existing(part, pieces)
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
            await asyncio.to_thread(remove_second_name, existing.part.path, final_path)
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
            self._tell("No network is connected. Waiting for one.")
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
            raise DownloadError(f"Not connected: {missing}.", ErrorCode.NOT_CONNECTED)
        if missing:
            self._tell(f"Not connected now, but may join later: {missing}")

    async def _in_pieces(
        self,
        report: LinkReport,
        url: str,
        checks: list[NetworkCheck],
        members: Sequence[Member],
    ) -> Path:
        first = checks[0].reply.file
        assert first is not None
        existing = self._existing
        # Compare every later reply with the version that the file was started with.
        version = existing.part.version if existing else FileVersion.of(first)
        assert version.size is not None
        size = self._total = version.size
        platform = self._platform
        taking_part = members
        if report.reason is SingleReason.FILE_DIFFERS:
            name = checks[0].interface_name
            self._tell(f"{report.explanation} Using only {name}.")
            platform = only_networks(platform, (name,))
            taking_part = [item for item in members if item.name == name]
        elif (chosen := self._request.networks) and len(chosen) == 1:
            # Others may be connected, so do not say that this is the only one.
            self._tell(f"Using only {chosen[0]}, as you chose.")
        elif report.reason is not None and not any(
            check.unfinished for check in report.checks
        ):
            self._tell(report.explanation)
        await self._take_part(taking_part, members)

        connections = self._request.connections
        piece_size = existing.part.piece_size if existing else None
        # The recorded piece numbers only fit the old piece size.
        piece_size = piece_size or choose_piece_size(size, connections * len(checks))
        self._piece_size = piece_size
        board = self._board = PieceBoard(
            split_file(size, piece_size),
            self._limits,
            self._working,
            existing.pieces if existing else {},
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
                        check.interface: check.reply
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

    async def _take_part(
        self, members: Sequence[Member], connected: Sequence[Member]
    ) -> None:
        self._members.keep_only(members)
        for member in connected:
            if member not in members:
                # Seen only if it joined in an earlier run.
                member.status = NetworkStatus.STOPPED
                member.note = "It is not used for this file"
        await self._members.join(members)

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
            self._members.all,
            self._limits,
            on_saved,
        )

    def _working(self) -> set[int]:
        return {member.id for member in self._members.all if member.is_working()}

    async def _in_one_go(
        self, report: LinkReport, url: str, members: Sequence[Member]
    ) -> Path:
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
        usable = {check.interface_name for check in checks}
        await self._take_part(
            [item for item in members if item.name in usable], members
        )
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
                version,
                self._members,
                part,
                checkpoint,
                self._limits,
                self._warn_of_downgrade,
            )
            self._count_done = lambda: whole.done_bytes
            async with checkpoint.running():
                await whole.run()
            self._total = whole.done_bytes
            if whole.network is not None and whole.done_bytes:
                # Every byte is there. Reading it can now be paused and continued.
                await self._store.record_as_one_piece(
                    self._id, whole.done_bytes, whole.network
                )
            return await self._complete(part)

    async def _complete(self, part: PartFile) -> Path:
        """Also without a checksum the file is read, because its SHA-256 is shown."""
        await self._store.change_state(self._id, DownloadState.VERIFYING)
        self._show_verified(0)
        try:
            sha256 = await read_fingerprint(
                part, self._request.checksum, self._disk, self._show_verified
            )
        finally:
            self._verified_bytes = None
        # If we are cancelled during this last step, the complete file stays.
        return await finish_first(asyncio.create_task(self._publish(part, sha256)))

    def _show_verified(self, count: int) -> None:
        self._verified_bytes = count

    async def _publish(self, part: PartFile, sha256: str) -> Path:
        """Each step is safe on disk before the next one relies on it."""
        await asyncio.to_thread(sync_part, part, self._disk)
        number, moved = 0, False
        while not moved:
            target, number = await asyncio.to_thread(find_free_name, part, number)
            # Recorded first: after a kill, this says where the file may be. Its inode
            # then shows whether it is really ours.
            await self._store.set_final_path(self._id, target, sha256)
            moved = await asyncio.to_thread(move_to_free_name, part, target, self._disk)
        self.unfinished = None
        await asyncio.to_thread(sync_folder, target.parent, self._disk)
        await self._store.complete(self._id)
        return target
