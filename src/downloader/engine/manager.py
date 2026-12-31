"""Run several downloads in one program, for the dashboard.

The manager owns the running downloads. Others call its methods and never change a
download themselves. Everything here runs in the event loop.
"""

import asyncio
from collections import deque
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path

from downloader.engine import actions
from downloader.engine.actions import FINISHED, hold_or_refuse, open_store
from downloader.engine.downloader import Download, Progress, saved_progress
from downloader.engine.local import LocalSystem
from downloader.engine.models import (
    DownloadError,
    DownloadRequest,
    ErrorCode,
    Limits,
)
from downloader.engine.pieces import ShownPiece
from downloader.engine.resume import ResumeOptions, show_part
from downloader.engine.states import RUNNING_STATES, DownloadState
from downloader.netif.source import Platform
from downloader.store.downloads import DownloadStore
from downloader.store.models import DownloadRecord
from downloader.store.settings import Settings

# The newest messages of each download. Older ones are dropped.
MOST_MESSAGES = 20


@dataclass(frozen=True, slots=True)
class DownloadView:
    """One download as the dashboard shows it."""

    record: DownloadRecord
    progress: Progress
    messages: tuple[str, ...] = ()


@dataclass(slots=True)
class _Run:
    """A download that has one of the places."""

    task: asyncio.Task[None]
    # None until the lock is taken and the record is read.
    download: Download | None = None


@dataclass(slots=True)
class _Known:
    """What this program remembers about a download, whatever its state."""

    # One action at a time: a cancel must not run into a resume.
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    messages: deque[str] = field(default_factory=lambda: deque(maxlen=MOST_MESSAGES))


class DownloadManager:
    """Create it with open_manager()."""

    def __init__(
        self,
        platform: Platform,
        local: LocalSystem,
        store: DownloadStore,
        group: asyncio.TaskGroup,
        max_running: int,
        limits: Limits,
    ) -> None:
        self._platform = platform
        self._local = local
        self._store = store
        self._group = group
        self._max_running = max_running
        self._limits = limits
        self._running: dict[int, _Run] = {}
        # The queue: who waited longest is first. Only downloads that were queued
        # here, because a terminal may be about to start its own.
        self._waiting: dict[int, ResumeOptions] = {}
        self._known: dict[int, _Known] = {}
        self._stopping = False

    # --- what the dashboard shows -------------------------------------------------

    async def view(self, download_id: int) -> DownloadView:
        return await self._view(await self._store.get(download_id))

    async def views(self) -> list[DownloadView]:
        """Every recorded download, also those of a terminal."""
        return [await self._view(record) for record in await self._store.list_all()]

    async def _view(self, record: DownloadRecord) -> DownloadView:
        known = self._known.get(record.id)
        messages = tuple(known.messages) if known else ()
        download = self._download(record.id)
        if download is not None and record.state in RUNNING_STATES:
            return DownloadView(record, download.progress(), messages)
        return DownloadView(record, await saved_progress(self._store, record), messages)

    async def pieces(self, download_id: int) -> list[ShownPiece]:
        """In order. Empty if the file is not downloaded in pieces, or not yet."""
        download = self._download(download_id)
        if download is not None and (pieces := download.pieces()):
            return pieces
        record = await self._store.get(download_id)
        if record.part is None:
            return []
        return show_part(record.part, await self._store.completed_pieces(download_id))

    def _download(self, download_id: int) -> Download | None:
        run = self._running.get(download_id)
        return run.download if run else None

    # --- what the user can do -----------------------------------------------------

    async def create(self, request: DownloadRequest) -> DownloadView:
        self._refuse_while_stopping()
        record = await self._store.add(request)
        self._enqueue(record.id, ResumeOptions())
        return await self.view(record.id)

    async def pause(self, download_id: int) -> DownloadView:
        """Returns when the progress is saved. Harmless if it is paused already."""
        async with self._only_action(download_id):
            if not await self._stop_ours(download_id):
                await self._pause_waiting(download_id)
            return await self.view(download_id)

    async def _pause_waiting(self, download_id: int) -> None:
        """Pause one that has no place yet, or explain why it cannot be paused."""
        state = (await self._store.get(download_id)).state
        if state is DownloadState.PAUSED:
            return
        if state not in RUNNING_STATES | {DownloadState.QUEUED}:
            raise DownloadError(
                f"Download {download_id} is {state}, so there is nothing to pause.",
                ErrorCode.ALREADY_COMPLETE
                if state is DownloadState.COMPLETED
                else ErrorCode.USE_RETRY,
            )
        # Refused if a terminal is running it. Only that terminal can pause it.
        async with hold_or_refuse(self._local, download_id):
            await self._store.change_state(download_id, DownloadState.PAUSED)

    async def resume(
        self,
        download_id: int,
        options: ResumeOptions | None = None,
        *,
        networks: tuple[str, ...] | None = None,
    ) -> DownloadView:
        return await self._continue(download_id, options, networks, retry=False)

    async def retry(
        self,
        download_id: int,
        options: ResumeOptions | None = None,
        *,
        networks: tuple[str, ...] | None = None,
    ) -> DownloadView:
        return await self._continue(download_id, options, networks, retry=True)

    async def _continue(
        self,
        download_id: int,
        options: ResumeOptions | None,
        networks: tuple[str, ...] | None,
        *,
        retry: bool,
    ) -> DownloadView:
        self._refuse_while_stopping()
        options = options or ResumeOptions()
        async with self._only_action(download_id):
            self._refuse_if_ours(download_id, ErrorCode.ALREADY_RUNNING)
            async with hold_or_refuse(self._local, download_id):
                if options.restart:
                    await actions.refuse_if_moved(await self._store.get(download_id))
                await actions.queue_again(
                    self._platform,
                    self._store,
                    download_id,
                    retry=retry,
                    networks=networks,
                )
            self._enqueue(download_id, options)
            return await self.view(download_id)

    async def cancel(
        self, download_id: int, *, delete_replaced: bool = False
    ) -> tuple[DownloadView, Path | None]:
        """Stop it if needed and delete its unfinished file. The user has agreed.

        Also gives the path of a file that was kept, because it may be another one.
        """
        async with self._only_action(download_id):
            await self._stop_ours(download_id)
            async with hold_or_refuse(self._local, download_id):
                kept = await actions.cancel(
                    self._store, download_id, delete_replaced=delete_replaced
                )
            return await self.view(download_id), kept

    async def replace_link(self, download_id: int, url: str) -> DownloadView:
        async with self._only_action(download_id):
            self._refuse_if_ours(download_id, ErrorCode.MUST_PAUSE)
            async with hold_or_refuse(self._local, download_id):
                await actions.replace_link(
                    self._platform,
                    self._store,
                    download_id,
                    url,
                    limits=self._limits,
                    tell=self._teller(download_id),
                )
            return await self.view(download_id)

    async def remove(self, download_id: int) -> None:
        """Take it off the list. A downloaded file is never touched."""
        async with self._only_action(download_id):
            self._refuse_if_ours(download_id, ErrorCode.MUST_PAUSE)
            async with hold_or_refuse(self._local, download_id):
                await actions.remove(self._store, download_id)
        self._known.pop(download_id, None)

    async def remove_finished(self) -> int:
        """Take every completed and cancelled download off the list."""
        removed = 0
        for record in await self._store.list_all():
            if record.state in FINISHED:
                # Someone may have retried or removed it since the list was read.
                with suppress(DownloadError):
                    await self.remove(record.id)
                    removed += 1
        return removed

    async def change_settings(self, settings: Settings) -> None:
        """A lower number of places stops nothing. It counts for the next start."""
        await self._store.settings.save(settings)
        self._max_running = settings.max_running
        self._start_waiting()

    # --- the queue ----------------------------------------------------------------

    async def start(self) -> None:
        """Continue with the downloads that were still waiting last time."""
        for record in await self._store.list_all():
            if record.state is DownloadState.QUEUED:
                self._enqueue(record.id, ResumeOptions())

    async def stop(self) -> None:
        """Pause what runs, and return when it is saved. The queue stays queued."""
        self._stopping = True
        tasks = [run.task for run in self._running.values()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks)

    def _enqueue(self, download_id: int, options: ResumeOptions) -> None:
        self._remembered(download_id).messages.clear()
        self._waiting[download_id] = options
        self._start_waiting()

    def _start_waiting(self) -> None:
        while (
            self._waiting
            and len(self._running) < self._max_running
            and not self._stopping
        ):
            download_id = next(iter(self._waiting))
            options = self._waiting.pop(download_id)
            task = self._group.create_task(self._run(download_id, options))
            self._running[download_id] = _Run(task)
            # Not in _run() itself: a task that is cancelled at once never starts.
            task.add_done_callback(self._when_ended(download_id))

    def _when_ended(self, download_id: int) -> Callable[[asyncio.Task[None]], None]:
        def ended(_: asyncio.Task[None]) -> None:
            del self._running[download_id]
            self._start_waiting()

        return ended

    async def _run(self, download_id: int, options: ResumeOptions) -> None:
        """Only a cancellation leaves here. One download must not end the others."""
        tell = self._teller(download_id)
        try:
            async with hold_or_refuse(self._local, download_id):
                record = await self._store.get(download_id)
                if record.state is not DownloadState.QUEUED:
                    # A terminal changed it while it was waiting.
                    return
                download = Download(
                    self._platform,
                    record,
                    self._store,
                    self._local.disk,
                    options=options,
                    limits=self._limits,
                    tell=tell,
                )
                self._running[download_id].download = download
                # run() itself records why a download failed.
                with suppress(Exception):
                    await download.run()
        except DownloadError as error:
            tell(str(error))
        except Exception as error:
            # The text could hold an address.
            tell(f"Unexpected error: {type(error).__name__}")

    async def _stop_ours(self, download_id: int) -> bool:
        """Pause it, if this manager runs it. False if it does not."""
        self._waiting.pop(download_id, None)
        run = self._running.get(download_id)
        if run is None:
            return False
        run.task.cancel()
        await asyncio.wait({run.task})
        # Cancelled before it really began, it is still queued.
        return (await self._store.get(download_id)).state is not DownloadState.QUEUED

    # --- helpers ------------------------------------------------------------------

    @asynccontextmanager
    async def _only_action(self, download_id: int) -> AsyncIterator[None]:
        # An unknown ID ends here, so it leaves no entry and no lock file.
        await self._store.get(download_id)
        async with self._remembered(download_id).lock:
            yield

    def _remembered(self, download_id: int) -> _Known:
        return self._known.setdefault(download_id, _Known())

    def _teller(self, download_id: int) -> Callable[[str], None]:
        return self._remembered(download_id).messages.append

    def _refuse_if_ours(self, download_id: int, code: ErrorCode) -> None:
        if download_id in self._running or download_id in self._waiting:
            text = (
                "is already running or waiting for its turn"
                if code is ErrorCode.ALREADY_RUNNING
                else "has to be paused first"
            )
            raise DownloadError(f"Download {download_id} {text}.", code)

    def _refuse_while_stopping(self) -> None:
        if self._stopping:
            raise DownloadError("Splice is stopping.", ErrorCode.STOPPING)


@asynccontextmanager
async def open_manager(
    platform: Platform,
    local: LocalSystem,
    *,
    limits: Limits | None = None,
) -> AsyncIterator[DownloadManager]:
    """Everything is paused and saved before this ends, whatever the reason."""
    async with open_store(local) as store:
        settings = await store.settings.load()
        async with asyncio.TaskGroup() as group:
            manager = DownloadManager(
                platform, local, store, group, settings.max_running, limits or Limits()
            )
            try:
                await manager.start()
                yield manager
            finally:
                await manager.stop()
