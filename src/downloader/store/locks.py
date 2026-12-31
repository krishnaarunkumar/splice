"""Make sure that only one process works on a download."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Protocol

from downloader.engine.states import RUNNING_STATES, DownloadState
from downloader.engine.tasks import finish_first
from downloader.store.downloads import DownloadStore

# Held by the dashboard server, so that there is only one. Download IDs start at 1.
SERVER_LOCK = 0


class DownloadLock(Protocol):
    def release(self) -> None: ...


class DownloadLocks(Protocol):
    """Both kinds of call may touch the disk, so run them in a thread."""

    def try_lock(self, download_id: int) -> DownloadLock | None:
        """None if another process holds it. A killed process holds nothing."""
        ...


@asynccontextmanager
async def hold(locks: DownloadLocks, download_id: int) -> AsyncIterator[bool]:
    """Gives False if another process is working on this download."""
    locking = asyncio.create_task(asyncio.to_thread(locks.try_lock, download_id))
    lock = None
    try:
        try:
            lock = await finish_first(locking)
        except asyncio.CancelledError:
            # The thread may have taken the lock after we were cancelled.
            if locking.exception() is None:
                lock = locking.result()
            raise
        yield lock is not None
    finally:
        if lock is not None:
            releasing = asyncio.create_task(asyncio.to_thread(lock.release))
            await finish_first(releasing)


async def pause_interrupted(store: DownloadStore, locks: DownloadLocks) -> list[int]:
    """Correct the records of downloads whose program was killed.

    A download that says it is running, but that nobody holds, was interrupted.
    """
    paused = []
    for record in await store.list_all():
        if record.state in RUNNING_STATES and await pause_if_interrupted(
            store, locks, record.id
        ):
            paused.append(record.id)
    return paused


async def pause_if_interrupted(
    store: DownloadStore, locks: DownloadLocks, download_id: int
) -> bool:
    async with hold(locks, download_id) as held:
        # It may have ended normally between reading the list and taking the lock.
        if not held or (await store.get(download_id)).state not in RUNNING_STATES:
            return False
        await store.change_state(download_id, DownloadState.PAUSED)
        return True
