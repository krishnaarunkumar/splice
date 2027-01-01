"""The commands that download: `splice get`, `resume` and `retry`."""

import asyncio
import os
import signal
import sys
import threading
import time
from collections.abc import Callable, Coroutine, Sequence
from contextlib import suppress
from typing import Any

from downloader.engine.actions import hold_or_refuse, open_store, queue_again
from downloader.engine.downloader import (
    Download,
    DownloadResult,
    NetworkProgress,
    Progress,
)
from downloader.engine.hints import with_hint
from downloader.engine.local import LocalSystem
from downloader.engine.models import DownloadError, DownloadRequest
from downloader.engine.resume import ResumeOptions
from downloader.engine.states import DownloadState
from downloader.engine.storage import WEAK_CHECKSUMS, ChecksumMismatchError
from downloader.netif.command import flatten_errors
from downloader.netif.source import (
    Platform,
    SystemCommandError,
    UnsupportedKernelError,
)
from downloader.probe.headers import clean
from downloader.store.downloads import DownloadStore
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


def network_names(networks: Sequence[NetworkProgress]) -> list[str]:
    """Interface names. If wlan0 was two Wi-Fis, their own names tell them apart."""
    names = [item.name for item in networks]
    return [
        f"{item.name} ({item.label})" if names.count(item.name) > 1 else item.name
        for item in networks
    ]


def _network_line(item: NetworkProgress, name: str) -> str:
    note = f" ({item.note})" if item.note else ""
    return (
        f"  {name}  {format_size(item.speed):>10}/s  "
        f"{format_size(item.bytes_used):>10} used  {item.pieces:>5} pieces  "
        f"{item.status}{note}"
    )


def format_progress(progress: Progress) -> list[str]:
    done, total = progress.done_bytes, progress.total_bytes
    if progress.verified_bytes is not None:
        # Everything is downloaded now, so this is about the disk and not the networks.
        percent = progress.verified_bytes * 100 // max(done, 1)
        action = (
            "Verifying the checksum"
            if progress.has_checksum
            else "Reading the file for its fingerprint"
        )
        return [
            f"{action}: {percent}%  "
            f"{format_size(progress.verified_bytes)} of {format_size(done)}"
        ]
    speed = sum(item.speed for item in progress.networks)
    if total:
        # Rounded down, so that 100% really means everything.
        percent = done * 100 // total
        first = f"{percent}%  {format_size(done)} of {format_size(total)}"
    else:
        first = f"{format_size(done)}, total size unknown"
    names = network_names(progress.networks)
    width = max((len(name) for name in names), default=0)
    return [
        f"{first}  {format_size(speed)}/s",
        *(
            _network_line(item, name.ljust(width))
            for item, name in zip(progress.networks, names, strict=True)
        ),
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
    names = network_names(networks)
    width = max((len(name) for name in names), default=0)
    lines = []
    for item, name in zip(networks, names, strict=True):
        share = item.saved_bytes / total if total else 0.0
        pieces = "piece " if item.pieces == 1 else "pieces"
        lines.append(
            f"  {name:<{width}}  {item.saved_bytes:>15,} bytes  {share:>6.1%}  "
            f"{item.pieces:>5} {pieces}  average {format_size(item.average_speed)}/s"
        )
        if item.extra_bytes:
            lines[-1] += f"  + {item.extra_bytes:,} bytes duplicated or retried"
    extra = sum(item.extra_bytes for item in networks)
    lines.append(f"Duplicated or retried in total: {extra:,} bytes.")
    return lines


def _verdict(result: DownloadResult) -> str:
    """Never call a file verified if nothing was compared, or only a weak checksum."""
    if weak := WEAK_CHECKSUMS.get(result.verified or ""):
        return f"Matches the {weak} checksum."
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
    async with open_store(local) as store:
        await store.get(download_id)
        async with hold_or_refuse(local, download_id):
            record = await queue_again(
                platform, store, download_id, retry=retry, networks=networks
            )
            await _download(platform, local, store, record, options)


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


def exit_code_of(action: Callable[[], None], download_id: int | None = None) -> int:
    """Run a command and explain its errors. 0 means that everything worked."""
    exit_code = 0
    try:
        action()
        # Find a closed pipe here, and not when Python ends.
        sys.stdout.flush()
    except* (DownloadError, SystemCommandError, UnsupportedKernelError) as errors:
        for error in flatten_errors(errors):
            text = (
                with_hint(error, download_id)
                if isinstance(error, DownloadError)
                else str(error)
            )
            print(f"splice: {text}", file=sys.stderr)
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
