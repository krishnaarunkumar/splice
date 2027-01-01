"""The order of writes, and what is left when something fails between them."""

import asyncio
import os
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from pathlib import Path

import pytest
from aiohttp import web
from engine_fakes import (
    KB,
    FileServer,
    check_saved,
    downloading,
    is_check,
    random_file,
    saved_state,
)

from downloader.engine import checkpoint
from downloader.engine.local_linux import LinuxDisk
from downloader.engine.models import Checksum
from downloader.engine.states import DownloadState
from downloader.engine.storage import (
    ChecksumMismatchError,
    PartFile,
    StorageError,
    write_at,
)
from downloader.store.downloads import DownloadStore
from downloader.store.migrations import StoreError
from downloader.store.models import Usage


class WatchedDisk(LinuxDisk):
    """Knows which writes would survive a power cut, and can fail."""

    def __init__(self, good_syncs: int | None = None) -> None:
        self.written: list[int] = []
        self.safe: set[int] = set()
        self.syncs = 0
        self._good_syncs = good_syncs

    def write(self, part: PartFile, data: bytearray, offset: int) -> None:
        write_at(part, data, offset)
        self.written.append(offset)

    def sync_data(self, descriptor: int) -> None:
        # Writes that finish during the sync may not be part of it.
        before = list(self.written)
        if self._good_syncs is not None and self.syncs >= self._good_syncs:
            # Like Linux, which reports a lost write only once.
            self._good_syncs = None
            raise OSError(5, "Input/output error")
        super().sync_data(descriptor)
        self.syncs += 1
        self.safe.update(before)


async def test_pieces_are_recorded_only_after_the_sync(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    disk = WatchedDisk()
    server = FileServer(random_file())
    piece_size = 256 * KB
    groups: list[int] = []
    real = DownloadStore.save_progress

    async def save(
        store: DownloadStore,
        number: int,
        pieces: Mapping[int, int],
        usage: Sequence[Usage],
    ) -> None:
        assert {index * piece_size for index in pieces} <= disk.safe
        groups.append(len(pieces))
        await real(store, number, pieces, usage)

    monkeypatch.setattr("downloader.engine.network.write_at", disk.write)
    monkeypatch.setattr(DownloadStore, "save_progress", save)
    async with downloading(server, tmp_path, disk=disk) as (download, _):
        check_saved(await download.run(), server)
    assert sum(groups) == len(disk.written) == 12


async def test_failed_sync_records_none_of_its_pieces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    disk = WatchedDisk(good_syncs=2)
    server = FileServer(random_file(), pause={0: 0.002, 1: 0.002})
    monkeypatch.setattr("downloader.engine.network.write_at", disk.write)
    async with downloading(server, tmp_path, disk=disk) as (download, _):
        with pytest.raises(StorageError, match="disk reported an error"):
            await download.run()
        used = sum(item.bytes_used for item in download.progress().networks)
    saved = await saved_state(tmp_path)
    assert saved.record.state is DownloadState.FAILED
    # A later sync would succeed, but proves nothing about the lost data.
    assert disk.syncs == 2
    assert {index * 256 * KB for index in saved.pieces} <= disk.safe
    assert len(saved.pieces) < len(disk.written)
    # The data was used all the same.
    assert saved.total("bytes_used") == used


async def test_failed_commit_records_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail(*_: object) -> None:
        raise StoreError("The database is full.")

    monkeypatch.setattr(DownloadStore, "save_progress", fail)
    async with downloading(FileServer(random_file()), tmp_path) as (download, _):
        with pytest.raises(StoreError):
            await download.run()
    saved = await saved_state(tmp_path)
    assert (saved.pieces, saved.usage) == (set(), [])
    assert saved.record.state is DownloadState.FAILED
    assert os.listdir(tmp_path) == ["file.bin.part"]


async def test_usage_of_unfinished_pieces_is_saved_while_running(
    tmp_path: Path,
) -> None:
    """What the database has at any moment is what a kill would leave."""
    stuck = asyncio.Event()

    async def trick(request: web.Request, network: int) -> web.StreamResponse | None:
        if is_check(request):
            return None
        response = web.StreamResponse(status=206, headers=server.headers())
        start, last = request.headers["Range"].removeprefix("bytes=").split("-")
        response.headers["Content-Range"] = f"bytes {start}-{last}/{len(server.data)}"
        response.content_length = int(last) - int(start) + 1
        await response.prepare(request)
        await response.write(server.data[int(start) : int(start) + 10 * KB])
        await stuck.wait()
        return response

    server = FileServer(random_file(), trick)
    async with downloading(server, tmp_path, connections=1) as (download, _):
        running = asyncio.create_task(download.run())
        async with asyncio.timeout(10):
            while True:
                await asyncio.sleep(0.02)
                saved = await saved_state(tmp_path)
                if saved.total("bytes_used") >= 20 * KB:
                    break
        assert saved.pieces == set()
        assert saved.total("saved_bytes") == 0
        running.cancel()
        await asyncio.wait({running})
        used = sum(item.bytes_used for item in download.progress().networks)
    assert (await saved_state(tmp_path)).total("bytes_used") == used


async def test_usage_goes_to_the_day_it_was_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    today = date(2026, 12, 31)
    monkeypatch.setattr(checkpoint, "local_today", lambda: today)
    server = FileServer(random_file(), pause={0: 0.005, 1: 0.005})
    async with downloading(server, tmp_path) as (download, _):
        running = asyncio.create_task(download.run())
        while not download.progress().done_bytes:  # noqa: ASYNC110
            await asyncio.sleep(0.005)
        today += timedelta(days=1)
        result = await running
    saved = await saved_state(tmp_path)
    by_day = {day: 0 for day in (date(2026, 12, 31), date(2027, 1, 1))}
    for item in saved.usage:
        by_day[item.day] += item.bytes_used
    assert all(by_day.values())
    assert sum(by_day.values()) == result.bytes_used
    assert saved.total("saved_bytes") == len(server.data)


async def test_finished_download_is_recorded(tmp_path: Path) -> None:
    server = FileServer(random_file())
    async with downloading(server, tmp_path, path="/file.bin?token=x") as (download, _):
        result = await download.run()
        assert download.unfinished is None
    record = (await saved_state(tmp_path)).record
    assert record.state is DownloadState.COMPLETED
    assert record.final_path == result.path
    assert record.request.url.endswith("/file.bin")
    assert record.part is not None
    # A rename keeps the inode, so the file can still be recognised.
    assert result.path.stat().st_ino == record.part.inode


async def test_failed_rename_keeps_the_part_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: object) -> None:
        raise OSError(5, "Input/output error")

    server = FileServer(random_file())
    monkeypatch.setattr(LinuxDisk, "move_to_free_name", fail)
    async with downloading(server, tmp_path) as (download, _):
        with pytest.raises(StorageError):
            await download.run()
    assert os.listdir(tmp_path) == ["file.bin.part"]
    assert (tmp_path / "file.bin.part").read_bytes() == server.data


async def test_wrong_checksum_is_recorded(tmp_path: Path) -> None:
    server = FileServer(random_file())
    wrong = Checksum("sha256", "0" * 64)
    async with downloading(server, tmp_path, checksum=wrong) as (download, _):
        with pytest.raises(ChecksumMismatchError):
            await download.run()
    saved = await saved_state(tmp_path)
    assert saved.record.state is DownloadState.FAILED
    assert "checksum is wrong" in (saved.record.error or "")
    assert (tmp_path / "file.bin.part").read_bytes() == server.data
