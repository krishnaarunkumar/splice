"""The `splice get` command."""

import asyncio
import sys
import time
from collections.abc import Sequence

from downloader.engine.downloader import (
    Download,
    DownloadResult,
    NetworkProgress,
    Progress,
)
from downloader.engine.local import LocalSystem
from downloader.engine.models import DownloadError, DownloadRequest
from downloader.netif.command import flatten_errors
from downloader.netif.source import (
    Platform,
    SystemCommandError,
    UnsupportedKernelError,
)
from downloader.probe.headers import clean
from downloader.store.database import DATABASE_NAME, open_database
from downloader.store.downloads import DownloadStore
from downloader.store.locks import hold, pause_interrupted
from downloader.store.migrations import StoreError
from downloader.store.models import DownloadRecord

SCREEN_SECONDS = 0.5
# A file or a pipe keeps every line, so write fewer of them.
PIPE_SECONDS = 5.0


def format_size(count: float) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if count < 1024:
            return f"{count:.0f} {unit}" if unit == "bytes" else f"{count:.1f} {unit}"
        count /= 1024
    return f"{count:.1f} TB"


def _network_line(item: NetworkProgress, name_width: int) -> str:
    note = f" ({item.note})" if item.note else ""
    return (
        f"  {item.name:<{name_width}}  {format_size(item.speed):>10}/s  "
        f"{format_size(item.bytes_used):>10} used  {item.pieces:>5} pieces  "
        f"{item.status}{note}"
    )


def format_progress(progress: Progress) -> list[str]:
    done, total = progress.done_bytes, progress.total_bytes
    speed = sum(item.speed for item in progress.networks)
    if total:
        # Rounded down, so that 100% really means everything.
        percent = done * 100 // total
        first = f"{percent}%  {format_size(done)} of {format_size(total)}"
    else:
        first = f"{format_size(done)}, total size unknown"
    width = max((len(item.name) for item in progress.networks), default=0)
    return [
        f"{first}  {format_size(speed)}/s",
        *(_network_line(item, width) for item in progress.networks),
    ]


class ProgressPrinter:
    """Redraws the progress on a screen; writes plain lines anywhere else."""

    def __init__(self) -> None:
        self._on_screen = sys.stdout.isatty()
        self._drawn = 0

    def tell(self, message: str) -> None:
        self._erase()
        print(message, flush=True)

    def show(self, progress: Progress) -> None:
        self._erase()
        lines = format_progress(progress)
        if self._on_screen:
            # Without wrapping, one line stays one row and can be erased.
            print("\x1b[?7l" + "\n".join(lines) + "\x1b[?7h", flush=True)
            self._drawn = len(lines)
        else:
            print("\n".join(lines), flush=True)

    def _erase(self) -> None:
        if self._drawn:
            print(f"\x1b[{self._drawn}A\x1b[J", end="")
            self._drawn = 0

    async def keep_showing(self, download: Download) -> None:
        while True:
            if (progress := download.progress()).networks:
                self.show(progress)
            await asyncio.sleep(SCREEN_SECONDS if self._on_screen else PIPE_SECONDS)


def format_network_totals(networks: Sequence[NetworkProgress]) -> list[str]:
    """What each network did. The bytes and shares are those of the saved file."""
    total = sum(item.saved_bytes for item in networks)
    width = max((len(item.name) for item in networks), default=0)
    lines = []
    for item in networks:
        share = item.saved_bytes / total if total else 0.0
        pieces = "piece " if item.pieces == 1 else "pieces"
        lines.append(
            f"  {item.name:<{width}}  {item.saved_bytes:>15,} bytes  {share:>6.1%}  "
            f"{item.pieces:>5} {pieces}  average {format_size(item.average_speed)}/s"
        )
        if item.extra_bytes:
            lines[-1] += f"  + {item.extra_bytes:,} bytes duplicated or retried"
    extra = sum(item.extra_bytes for item in networks)
    lines.append(f"Duplicated or retried in total: {extra:,} bytes.")
    return lines


def _summary(result: DownloadResult, seconds: float) -> str:
    speed = format_size(result.size / max(seconds, 0.001))
    return (
        f"Saved: {clean(str(result.path))}\n"
        f"{result.size:,} bytes in {seconds:.1f} s ({speed}/s). "
        f"Data used: {result.bytes_used:,} bytes."
    )


async def get_file(
    platform: Platform, local: LocalSystem, request: DownloadRequest
) -> None:
    async with open_database(local.state_folder / DATABASE_NAME) as database:
        store = DownloadStore(database)
        await pause_interrupted(store, local.locks)
        record = await store.add(request)
        async with hold(local.locks, record.id) as held:
            if not held:
                raise StoreError("Another Splice is working on this download.")
            await _download(platform, local, store, record)


async def _download(
    platform: Platform,
    local: LocalSystem,
    store: DownloadStore,
    record: DownloadRecord,
) -> None:
    printer = ProgressPrinter()
    download = Download(platform, record, store, local.disk, tell=printer.tell)
    printer.tell(f"Download {record.id}: checking the link on every network...")
    try:
        await _show_until_done(download, printer)
    finally:
        if download.unfinished is not None:
            printer.tell(
                f"The unfinished file is kept: {clean(str(download.unfinished))}\n"
                "This version cannot resume it yet."
            )


async def _show_until_done(download: Download, printer: ProgressPrinter) -> None:
    started = time.monotonic()
    async with asyncio.TaskGroup() as group:
        showing = group.create_task(printer.keep_showing(download))
        result = await download.run()
        showing.cancel()
    seconds = time.monotonic() - started
    progress = download.progress()
    printer.show(progress)
    printer.tell(_summary(result, seconds))
    printer.tell("\n".join(format_network_totals(progress.networks)))


def run_get(platform: Platform, local: LocalSystem, request: DownloadRequest) -> int:
    """Exit code 0 means that the complete file was saved."""
    exit_code = 0
    try:
        asyncio.run(get_file(platform, local, request))
    except* (DownloadError, SystemCommandError, UnsupportedKernelError) as errors:
        for error in flatten_errors(errors):
            print(f"splice: {error}", file=sys.stderr)
        exit_code = 1
    except* KeyboardInterrupt:
        print("Stopped.", file=sys.stderr)
        exit_code = 130
    return exit_code
