"""The part file: short writes, a full disk, names and clean-up."""

import asyncio
import errno
import hashlib
import os
import threading
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from pathlib import Path

import pytest

from downloader.engine import local_linux, storage
from downloader.engine.local_linux import LinuxDisk
from downloader.engine.models import Checksum
from downloader.engine.storage import (
    ChecksumMismatchError,
    PartFile,
    StorageError,
    find_free_name,
    move_to_free_name,
    numbered_name,
    open_part_file,
    parse_checksum,
    read_fingerprint,
    remove_second_name,
    write_at,
)
from downloader.engine.tasks import finish_first


def opened(
    folder: Path, name: str, size: int | None
) -> AbstractAsyncContextManager[PartFile]:
    async def remember(_: PartFile) -> None:
        pass

    return open_part_file(
        lambda: storage.create_part_file(folder, name, size), LinuxDisk(), remember
    )


def publish(part: PartFile) -> Path:
    target, _ = find_free_name(part, 0)
    assert move_to_free_name(part, target, LinuxDisk())
    return target


async def test_short_writes_are_continued(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = os.pwrite

    def short(descriptor: int, data: memoryview, offset: int) -> int:
        return real(descriptor, data[:7], offset)

    monkeypatch.setattr(os, "pwrite", short)
    data = os.urandom(100)
    async with opened(tmp_path, "a.bin", 100) as part:
        await asyncio.to_thread(write_at, part, data[50:], 50)
        await asyncio.to_thread(write_at, part, data[:50], 0)
        path = await asyncio.to_thread(publish, part)
    assert path == tmp_path / "a.bin"
    assert path.read_bytes() == data
    assert os.listdir(tmp_path) == ["a.bin"]


async def test_full_disk_is_explained_and_the_file_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(*_: object) -> int:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(os, "pwrite", full)
    with pytest.raises(StorageError, match="disk is full"):
        async with opened(tmp_path, "a.bin", 1) as part:
            await asyncio.to_thread(write_at, part, b"x", 0)
    assert os.listdir(tmp_path) == ["a.bin.part"]


async def test_too_little_space_is_noticed_first(tmp_path: Path) -> None:
    with pytest.raises(StorageError, match="Not enough free disk space"):
        async with opened(tmp_path, "a.bin", 2**62):
            pass
    assert os.listdir(tmp_path) == []


async def test_missing_folder(tmp_path: Path) -> None:
    with pytest.raises(StorageError, match="does not exist"):
        async with opened(tmp_path / "no", "a.bin", 1):
            pass


async def test_existing_files_are_never_replaced(tmp_path: Path) -> None:
    (tmp_path / "a.bin").write_text("mine")
    (tmp_path / "a (1).bin.part").write_text("mine too")
    async with opened(tmp_path, "a.bin", 1) as part:
        assert part.path.name == "a (2).bin.part"
        # Somebody takes the name while the download runs.
        (tmp_path / "a (2).bin").write_text("also mine")
        path = await asyncio.to_thread(publish, part)
    assert path.name == "a (2) (1).bin"
    assert (tmp_path / "a.bin").read_text() == "mine"
    assert (tmp_path / "a (1).bin.part").read_text() == "mine too"
    assert (tmp_path / "a (2).bin").read_text() == "also mine"


def refuse(number: int) -> Callable[..., None]:
    def refused(*_: object) -> None:
        raise OSError(number, os.strerror(number))

    return refused


@pytest.mark.parametrize("safe_rename", [True, False])
async def test_taken_name_is_never_replaced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, safe_rename: bool
) -> None:
    if not safe_rename:
        monkeypatch.setattr(local_linux, "_rename_to_free_name", refuse(errno.EINVAL))
    (tmp_path / "empty").touch()
    (tmp_path / "broken link").symlink_to("nowhere")
    async with opened(tmp_path, "a.bin", 1) as part:
        for name in ("empty", "broken link"):
            assert not move_to_free_name(part, tmp_path / name, LinuxDisk())
        assert part.path.exists()
        assert move_to_free_name(part, tmp_path / "a.bin", LinuxDisk())
        assert (tmp_path / "a.bin").stat().st_ino == part.inode
    assert (tmp_path / "empty").stat().st_size == 0
    assert (tmp_path / "broken link").is_symlink()
    assert sorted(os.listdir(tmp_path)) == ["a.bin", "broken link", "empty"]


async def test_drive_without_any_safe_rename(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(local_linux, "_rename_to_free_name", refuse(errno.EINVAL))
    monkeypatch.setattr(os, "link", refuse(errno.EPERM))
    async with opened(tmp_path, "a.bin", 1) as part:
        with pytest.raises(StorageError, match=r"kept as .*a\.bin\.part"):
            move_to_free_name(part, tmp_path / "a.bin", LinuxDisk())
    assert os.listdir(tmp_path) == ["a.bin.part"]


def test_only_a_second_name_of_the_same_file_is_removed(tmp_path: Path) -> None:
    part, final = tmp_path / "a.part", tmp_path / "a"
    final.write_text("same")
    part.write_text("same")
    remove_second_name(part, final)
    assert part.exists()
    part.unlink()
    os.link(final, part)
    remove_second_name(part, final)
    assert os.listdir(tmp_path) == ["a"]


def test_long_names_leave_room_for_the_ending() -> None:
    name = numbered_name("ü" * 200 + ".iso", 123)
    assert name.endswith(" (123).iso")
    assert len((name + ".part").encode()) <= 255


async def test_checksum(tmp_path: Path) -> None:
    good = Checksum("sha256", hashlib.sha256(b"data").hexdigest())
    seen: list[int] = []
    async with opened(tmp_path, "good", 4) as part:
        await asyncio.to_thread(write_at, part, b"data", 0)
        await read_fingerprint(part, good, LinuxDisk(), seen.append)
        await asyncio.to_thread(publish, part)

    async def wrong() -> None:
        async with opened(tmp_path, "bad", 4) as part:
            await asyncio.to_thread(write_at, part, b"dada", 0)
            await read_fingerprint(part, good, LinuxDisk(), seen.append)

    with pytest.raises(ChecksumMismatchError):
        await wrong()
    # Kept, but never under its real name.
    assert sorted(os.listdir(tmp_path)) == ["bad.part", "good"]


def test_reading_a_checksum() -> None:
    assert parse_checksum("A" * 64) == Checksum("sha256", "a" * 64)
    assert parse_checksum("md5:" + "0" * 32) == Checksum("md5", "0" * 32)
    for wrong in ("", "abc", "crc32:12345678", "sha256:" + "g" * 64):
        with pytest.raises(ValueError, match=r"checksum has|use one of"):
            parse_checksum(wrong)


async def test_cancelling_while_the_file_is_created_still_records_it(
    tmp_path: Path,
) -> None:
    started, go_on = threading.Event(), threading.Event()
    real = storage.create_part_file

    def slow(folder: Path, name: str, size: int | None) -> storage.PartFile:
        started.set()
        go_on.wait(5)
        return real(folder, name, size)

    recorded: list[PartFile] = []

    async def remember(part: PartFile) -> None:
        recorded.append(part)

    async def use() -> None:
        async with open_part_file(
            lambda: slow(tmp_path, "a.bin", 1), LinuxDisk(), remember
        ):
            pytest.fail("the file must not be used after a cancellation")

    task = asyncio.create_task(use())
    await asyncio.to_thread(started.wait, 5)
    task.cancel()
    await asyncio.sleep(0)
    go_on.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert os.listdir(tmp_path) == ["a.bin.part"]
    assert [part.path.name for part in recorded] == ["a.bin.part"]
    with pytest.raises(OSError, match="Bad file descriptor"):
        os.fstat(recorded[0].descriptor)


async def test_cancellation_waits_for_the_thread() -> None:
    go_on = threading.Event()
    work = asyncio.create_task(asyncio.to_thread(go_on.wait, 5))
    waiter = asyncio.create_task(finish_first(work))
    await asyncio.sleep(0.01)
    for _ in range(2):
        waiter.cancel()
        await asyncio.sleep(0.01)
        assert not waiter.done()
    go_on.set()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    assert work.done()
