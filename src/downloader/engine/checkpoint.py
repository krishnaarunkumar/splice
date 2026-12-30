"""Record finished pieces and data usage, in an order that survives a power cut.

1. A worker writes the piece to the file. Linux may still keep it in memory.
2. fdatasync() returns when it is really on the disk.
3. One database transaction records the piece and the usage.

If the power fails before step 3, the piece is not recorded and is fetched again. A
recorded piece is always on the disk.
"""

import asyncio
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from datetime import date

from downloader.engine.local import Disk
from downloader.engine.member import Member
from downloader.engine.models import DownloadError, Limits, Piece
from downloader.engine.storage import PartFile, StorageError, sync_part
from downloader.engine.tasks import finish_first
from downloader.store.downloads import DownloadStore
from downloader.store.migrations import StoreError
from downloader.store.models import Usage


def local_today() -> date:
    """The user's calendar day, not the one in UTC."""
    return date.today()


@dataclass(frozen=True, slots=True)
class _Written:
    """In the file, but perhaps not on the disk yet."""

    network: str
    size: int
    # None for a file that was downloaded in one go.
    piece: Piece | None


@dataclass(frozen=True, slots=True)
class _Counted:
    """What the database already has of one network."""

    bytes_used: int = 0
    check_bytes: int = 0
    seconds: float = 0.0


class Checkpoint:
    def __init__(
        self,
        store: DownloadStore,
        download_id: int,
        part: PartFile,
        disk: Disk,
        members: Mapping[str, Member],
        limits: Limits,
        on_saved: Callable[[Piece], None] = lambda _: None,
    ) -> None:
        self._store = store
        self._download_id = download_id
        self._part = part
        self._disk = disk
        self._members = members
        self._limits = limits
        self._on_saved = on_saved
        self._written: list[_Written] = []
        self._new_piece = asyncio.Event()
        # Earlier runs are already recorded, so only what comes now is new.
        self._counted = {name: _total(member) for name, member in members.items()}
        self._sync_failed = False
        self._store_failed = False

    def add(self, network: str, size: int, piece: Piece | None = None) -> None:
        """Call only after the data was written to the file."""
        self._written.append(_Written(network, size, piece))
        self._new_piece.set()

    @asynccontextmanager
    async def running(self) -> AsyncIterator[None]:
        """Save while the block runs, and one last time when it ends."""
        try:
            async with asyncio.TaskGroup() as group:
                saving = group.create_task(self._save_regularly())
                try:
                    yield
                finally:
                    saving.cancel()
        except BaseException:
            # The first problem is the one to report. What could not be saved is
            # only fetched again.
            with suppress(DownloadError):
                await self._save()
            raise
        await self._save()

    async def _save_regularly(self) -> None:
        while True:
            # Pieces that arrive during a save wait here and form the next group,
            # so a slow disk means larger groups and not waiting workers.
            with suppress(TimeoutError):
                async with asyncio.timeout(self._limits.usage_seconds):
                    await self._new_piece.wait()
            self._new_piece.clear()
            await self._save()

    async def _save(self) -> None:
        # Never stop between the commit and remembering what was committed.
        await finish_first(asyncio.create_task(self._save_now()))

    async def _save_now(self) -> None:
        group, self._written = self._written, []
        if self._store_failed:
            # We cannot know what the last commit did, so do not count it again.
            return
        await self._sync(group)
        if self._sync_failed:
            # After an error, Linux may drop the data and report success next time.
            group = []
        totals = {name: _total(member) for name, member in self._members.items()}
        usage = self._new_usage(totals, group)
        if not usage:
            return
        pieces = [item.piece.index for item in group if item.piece is not None]
        try:
            await self._store.save_progress(self._download_id, pieces, usage)
        except StoreError:
            self._store_failed = True
            raise
        self._counted = totals
        for item in group:
            self._members[item.network].stats.add_saved(item.size)
            if item.piece is not None:
                self._on_saved(item.piece)

    async def _sync(self, group: list[_Written]) -> None:
        if not group or self._sync_failed:
            return
        try:
            await asyncio.to_thread(sync_part, self._part, self._disk)
        except StorageError:
            self._sync_failed = True
            raise

    def _new_usage(
        self, totals: Mapping[str, _Counted], group: list[_Written]
    ) -> list[Usage]:
        """Only what was added since the last commit, so nothing counts twice."""
        day = local_today()
        usage = []
        for name, total in totals.items():
            before = self._counted.get(name, _Counted())
            sizes = [item.size for item in group if item.network == name]
            if total == before and not sizes:
                continue
            usage.append(
                Usage(
                    name,
                    self._members[name].type,
                    day,
                    total.bytes_used - before.bytes_used,
                    sum(sizes),
                    total.check_bytes - before.check_bytes,
                    len(sizes),
                    total.seconds - before.seconds,
                )
            )
        return usage


def _total(member: Member) -> _Counted:
    stats = member.stats
    return _Counted(stats.bytes_used, stats.check_bytes, member.joined_seconds())
