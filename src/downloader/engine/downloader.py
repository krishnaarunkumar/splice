"""One download from the link to the finished file."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from downloader.engine.member import Member, NetworkStatus
from downloader.engine.models import (
    DownloadError,
    DownloadRequest,
    FileVersion,
    Limits,
)
from downloader.engine.network import PieceJob
from downloader.engine.pieces import PieceBoard, choose_piece_size, split_file
from downloader.engine.storage import (
    PartFile,
    open_part_file,
    publish,
    verify_checksum,
)
from downloader.engine.supervisor import Supervisor
from downloader.engine.tasks import finish_first
from downloader.engine.whole import WholeDownload
from downloader.netif.models import NetworkInterface
from downloader.netif.source import NetworkSource, Platform
from downloader.probe.checker import check_link
from downloader.probe.models import (
    LinkReport,
    LinkResult,
    NetworkCheck,
    Outcome,
    SingleReason,
)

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


class Download:
    def __init__(
        self,
        platform: Platform,
        request: DownloadRequest,
        *,
        limits: Limits | None = None,
        tell: Callable[[str], None] = lambda _: None,
    ) -> None:
        self._platform = platform
        self._request = request
        self._limits = limits or Limits()
        self._tell = tell
        self._members: dict[str, Member] = {}
        self._total: int | None = None
        self._count_done: Callable[[], int] = lambda: 0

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
        request = self._request
        if request.networks is not None:
            self._platform = _only(self._platform, request.networks)
            await self._report_missing(request.networks)
        report = await check_link(self._platform, request.url)
        if report.result not in _DOWNLOADABLE or report.url is None:
            raise LinkRefusedError(report)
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
        async with open_part_file(self._request.folder, first.name, size) as part:
            await Supervisor(
                platform,
                url,
                FileVersion.of(first),
                PieceJob(board, part, connections, self._limits),
                self._members,
                {check.interface_name: check.reply for check in report.checks},
            ).run()
            return await self._complete(part)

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
        async with open_part_file(self._request.folder, first.name, first.size) as part:
            whole = WholeDownload(
                self._platform, url, checks, self._members, part, self._limits
            )
            self._count_done = lambda: whole.done_bytes
            await whole.run()
            return await self._complete(part)

    async def _complete(self, part: PartFile) -> Path:
        if self._request.checksum is not None:
            self._tell("Verifying the checksum...")
            await verify_checksum(part, self._request.checksum)
        # If we are cancelled during this last step, the complete file stays.
        return await finish_first(asyncio.create_task(asyncio.to_thread(publish, part)))
