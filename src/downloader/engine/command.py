"""The commands that download: `splice get`, `resume` and `retry`."""

import asyncio
import os
import signal
import sys
import threading
import time
from collections.abc import AsyncIterator, Callable, Coroutine, Sequence
from contextlib import asynccontextmanager, suppress
from typing import Any

from downloader.engine.downloader import (
    Download,
    DownloadResult,
    NetworkProgress,
    Progress,
)
from downloader.engine.local import LocalSystem
from downloader.engine.models import DownloadError, DownloadRequest
from downloader.engine.resume import ResumeOptions
from downloader.engine.states import DownloadState
from downloader.engine.storage import ChecksumMismatchError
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
    if progress.verified_bytes is not None:
        # Everything is downloaded now, so this is about the disk and not the networks.
        percent = progress.verified_bytes * 100 // max(done, 1)
        return [
            f"Verifying the checksum: {percent}%  "
            f"{format_size(progress.verified_bytes)} of {format_size(done)}"
        ]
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
            # Back to the first column too: Ctrl+C makes the terminal print "^C", and
            # erasing would then start after it.
            print(f"\r\x1b[{self._drawn}A\x1b[J", end="")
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


def _verdict(result: DownloadResult) -> str:
    """Never call a file verified if nothing was compared."""
    if result.verified:
        return f"Verified: the {result.verified} checksum is right."
    text = "Complete, checksum not provided."
    if result.downgraded:
        text += (
            " Warning: the file came over http and may have been changed on the way."
        )
    return text


def _summary(result: DownloadResult, seconds: float) -> str:
    new = result.size - result.earlier_bytes
    speed = format_size(new / max(seconds, 0.001))
    earlier = (
        f"{result.earlier_bytes:,} bytes were already there. "
        if result.earlier_bytes
        else ""
    )
    return (
        f"Saved: {clean(str(result.path))}\n{_verdict(result)}\n"
        f"{earlier}{new:,} bytes in {seconds:.1f} s ({speed}/s). "
        f"Data used: {result.bytes_used:,} bytes."
    )


@asynccontextmanager
async def open_store(local: LocalSystem) -> AsyncIterator[DownloadStore]:
    async with open_database(local.state_folder / DATABASE_NAME) as database:
        store = DownloadStore(database)
        await pause_interrupted(store, local.locks)
        yield store


@asynccontextmanager
async def hold_or_refuse(local: LocalSystem, download_id: int) -> AsyncIterator[None]:
    async with hold(local.locks, download_id) as held:
        if not held:
            raise DownloadError(
                f"Download {download_id} is running in another terminal. "
                "Press Ctrl+C there to pause it first."
            )
        yield


async def get_file(
    platform: Platform, local: LocalSystem, request: DownloadRequest
) -> None:
    async with open_store(local) as store:
        record = await store.add(request)
        async with hold_or_refuse(local, record.id):
            await _download(platform, local, store, record, ResumeOptions())


async def continue_file(
    platform: Platform,
    local: LocalSystem,
    download_id: int,
    options: ResumeOptions,
    *,
    retry: bool,
    networks: tuple[str, ...] | None = None,
) -> None:
    """`networks` replaces the earlier choice. Empty means every network."""
    async with open_store(local) as store:
        await store.get(download_id)
        async with hold_or_refuse(local, download_id):
            state = (await store.get(download_id)).state
            check_can_continue(download_id, state, retry=retry)
            if networks is not None:
                await _change_networks(platform, store, download_id, networks)
            if state is not DownloadState.QUEUED:
                await store.change_state(download_id, DownloadState.QUEUED)
            record = await store.get(download_id)
            await _download(platform, local, store, record, options)


async def _change_networks(
    platform: Platform,
    store: DownloadStore,
    download_id: int,
    networks: tuple[str, ...],
) -> None:
    if networks:
        # Before anything is changed, so that a wrong name does no harm.
        found = await platform.network_source.list_interfaces()
        if not any(interface.name in networks for interface in found):
            raise DownloadError(
                f"Not connected: {', '.join(networks)}. Run `splice networks` to see "
                "the names."
            )
    await store.set_networks(download_id, networks or None)


def check_can_continue(download_id: int, state: DownloadState, *, retry: bool) -> None:
    right = (
        {DownloadState.FAILED, DownloadState.CANCELLED}
        if retry
        else {DownloadState.PAUSED, DownloadState.QUEUED}
    )
    if state in right:
        return
    if state is DownloadState.COMPLETED:
        raise DownloadError(f"Download {download_id} is already complete.")
    other = "resume" if retry else "retry"
    raise DownloadError(
        f"Download {download_id} is {state}. Use `splice {other} {download_id}`."
    )


async def _download(
    platform: Platform,
    local: LocalSystem,
    store: DownloadStore,
    record: DownloadRecord,
    options: ResumeOptions,
) -> None:
    printer = ProgressPrinter()
    download = Download(
        platform, record, store, local.disk, options=options, tell=printer.tell
    )
    printer.tell(f"Download {record.id}: checking the link on every network...")
    try:
        await _show_until_done(download, printer)
    except BaseException as error:
        if download.unfinished is not None:
            kept = clean(str(download.unfinished))
            printer.tell(f"The unfinished file is kept: {kept}")
        # A broken database is already the reason why we are here.
        with suppress(StoreError):
            if hint := _next_step(await store.get(record.id), error):
                printer.tell(hint)
        raise


def _next_step(record: DownloadRecord, error: BaseException) -> str | None:
    number = record.id
    group = error if isinstance(error, BaseExceptionGroup) else None
    if group and group.subgroup(ChecksumMismatchError):
        # Trying again would only read the same wrong file once more.
        return f"Start again from zero: `splice retry {number} --restart`."
    if record.state is DownloadState.FAILED:
        text = (
            f"Try again: `splice retry {number}`. "
            f"Start again from zero: `splice retry {number} --restart`."
        )
        if record.part is not None and record.part.piece_size is not None:
            text += f"\nIf the link expired: `splice replace-link {number} NEW_LINK`."
        return text
    if record.state is DownloadState.COMPLETED:
        # Ctrl+C came during the very last step.
        return f"The download is complete: {clean(str(record.final_path))}"
    # With an error, the error itself says what can be done.
    return None if record.error else f"Continue later: `splice resume {number}`."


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


def run_async[T](work: Coroutine[Any, Any, T]) -> T:
    """asyncio.run(), and SIGTERM pauses just like Ctrl+C."""

    async def with_signal() -> T:
        # Signals only reach the main thread. Tests run commands in others.
        if threading.current_thread() is threading.main_thread():
            task = asyncio.current_task()
            assert task is not None
            asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, task.cancel)
        return await work

    return asyncio.run(with_signal())


def exit_code_of(action: Callable[[], None]) -> int:
    """Run a command and explain its errors. 0 means that everything worked."""
    exit_code = 0
    try:
        action()
        # Find a closed pipe here, and not when Python ends.
        sys.stdout.flush()
    except* (DownloadError, SystemCommandError, UnsupportedKernelError) as errors:
        for error in flatten_errors(errors):
            print(f"splice: {error}", file=sys.stderr)
        exit_code = 1
    except* KeyboardInterrupt:
        print("Stopped.", file=sys.stderr)
        exit_code = 128 + signal.SIGINT
    except* asyncio.CancelledError:
        print("Stopped.", file=sys.stderr)
        exit_code = 128 + signal.SIGTERM
    except* BrokenPipeError:
        # Ctrl+C also stops the `tee` in `splice get ... | tee log`. The download is
        # recorded by now, and nobody is left to read our output.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        exit_code = 1
    return exit_code


def run_get(platform: Platform, local: LocalSystem, request: DownloadRequest) -> int:
    """Exit code 0 means that the complete file was saved."""
    return exit_code_of(lambda: run_async(get_file(platform, local, request)))
