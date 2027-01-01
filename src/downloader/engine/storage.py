"""The file on disk. Functions that are not `async` block: run them in a thread."""

import asyncio
import errno
import hashlib
import os
import shutil
from collections.abc import AsyncIterator, Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path

from downloader.engine.local import Disk
from downloader.engine.models import Checksum, DownloadError, ErrorCode
from downloader.engine.tasks import finish_first
from downloader.probe.headers import NAME_BYTES, clean, shorten

PART_SUFFIX = ".part"
# Room for ".part" and a number such as " (123)".
_LONGEST_NAME = NAME_BYTES - 15
_HASH_STEP = 8 * 1024 * 1024
CHECKSUM_LENGTHS = {"sha256": 64, "sha512": 128, "sha1": 40, "md5": 32}
# Somebody can prepare two different files with the same code. So these only show that
# nothing was damaged by accident, and the file is never called verified.
WEAK_CHECKSUMS = {"sha1": "SHA-1", "md5": "MD5"}


class StorageError(DownloadError):
    """The disk or the folder has a problem. No network can solve that."""

    code = ErrorCode.STORAGE


class ChecksumMismatchError(DownloadError):
    code = ErrorCode.WRONG_CHECKSUM


@dataclass(frozen=True, slots=True)
class PartFile:
    """An open, unfinished download."""

    descriptor: int
    path: Path
    # The name the user should get, if it is still free at the end.
    wanted_name: str
    # Tells this file from another one that later has the same path.
    inode: int


def _explain(error: OSError) -> StorageError:
    if error.errno in (errno.ENOSPC, errno.EDQUOT):
        return StorageError("The disk is full.")
    if error.errno == errno.EFBIG:
        return StorageError("This drive cannot hold a file this large.")
    if error.errno in (errno.EACCES, errno.EPERM, errno.EROFS):
        return StorageError("The folder cannot be written to.")
    return StorageError(f"The disk reported an error: {error.strerror}.")


def numbered_name(name: str, number: int) -> str:
    """`file.iso`, `file (1).iso`, `file (2).iso` and so on."""
    name = shorten(name, _LONGEST_NAME)
    if number == 0:
        return name
    path = Path(name)
    return f"{path.stem} ({number}){path.suffix}"


def create_part_file(folder: Path, name: str, size: int | None) -> PartFile:
    # safe_filename() already made sure of this. A mistake there must not be enough
    # to write outside the folder that the user chose.
    if name in ("", ".", "..") or "/" in name or "\0" in name:
        raise StorageError("The server gave a file name that cannot be used.")
    try:
        if not folder.is_dir():
            raise StorageError(f"The folder does not exist: {folder}")
        _check_space(folder, size or 0)
        number = 0
        while True:
            wanted = numbered_name(name, number)
            path = folder / (wanted + PART_SUFFIX)
            number += 1
            if os.path.lexists(folder / wanted):
                continue
            try:
                # O_EXCL fails if the file exists, so nothing is ever replaced.
                flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC
                descriptor = os.open(path, flags, 0o666)
            except FileExistsError:
                continue
            return PartFile(descriptor, path, wanted, os.fstat(descriptor).st_ino)
    except OSError as error:
        raise _explain(error) from error


class PartProblem(Enum):
    MISSING = auto()
    WRONG_SIZE = auto()
    OTHER_INODE = auto()


def reopen_part_file(
    path: Path, wanted_name: str, size: int, inode: int | None, *, may_be_empty: bool
) -> PartFile | PartProblem:
    """Open an earlier part file, if it is as we left it. No inode: do not compare."""
    try:
        try:
            descriptor = os.open(path, os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW)
        except FileNotFoundError:
            return PartProblem.MISSING
        problem = None
        try:
            # Ask the open file, not the path: the path could change in between.
            found = os.fstat(descriptor)
            if found.st_size != size and not (may_be_empty and found.st_size == 0):
                problem = PartProblem.WRONG_SIZE
            elif inode is not None and found.st_ino != inode:
                problem = PartProblem.OTHER_INODE
            else:
                _check_space(path.parent, size - found.st_blocks * 512)
                return PartFile(descriptor, path, wanted_name, found.st_ino)
        except BaseException:
            os.close(descriptor)
            raise
        os.close(descriptor)
        return problem
    except OSError as error:
        raise _explain(error) from error


def _check_space(folder: Path, needed: int) -> None:
    free = shutil.disk_usage(folder).free
    if needed > free:
        raise StorageError(
            f"Not enough free disk space: the file needs {needed:,} bytes and "
            f"{free:,} are free."
        )


class PartCheck(Enum):
    SAME = auto()
    MISSING = auto()
    # Perhaps another file. On FAT drives it can still be ours.
    REPLACED = auto()


def look_at_part(path: Path, inode: int) -> PartCheck:
    try:
        found = path.lstat()
    except FileNotFoundError:
        return PartCheck.MISSING
    except OSError as error:
        raise _explain(error) from error
    return PartCheck.SAME if found.st_ino == inode else PartCheck.REPLACED


def delete_part(path: Path, inode: int, *, even_if_replaced: bool) -> PartCheck:
    """The only place that deletes a part file. Call it after the user agreed.

    Says what was found. A replaced file is kept, unless the user agreed to that too.
    """
    found = look_at_part(path, inode)
    if found is PartCheck.SAME or (found is PartCheck.REPLACED and even_if_replaced):
        try:
            path.unlink(missing_ok=True)
        except OSError as error:
            raise _explain(error) from error
    return found


def write_at(part: PartFile, data: bytes | bytearray, offset: int) -> None:
    """Safe from several threads at once: pwrite uses no shared file position."""
    view = memoryview(data)
    try:
        while view:
            # The kernel may write less than we asked for.
            written = os.pwrite(part.descriptor, view, offset)
            if written == 0:
                raise OSError(errno.EIO, "nothing could be written")
            view = view[written:]
            offset += written
    except OSError as error:
        raise _explain(error) from error


def set_size(part: PartFile, size: int) -> None:
    """Longer than before means empty space that takes no room on most disks."""
    try:
        os.ftruncate(part.descriptor, size)
    except OSError as error:
        raise _explain(error) from error


def sync_part(part: PartFile, disk: Disk) -> None:
    """Return when everything written so far is safely on the disk."""
    try:
        disk.sync_data(part.descriptor)
    except OSError as error:
        raise _explain(error) from error


def sync_folder(folder: Path, disk: Disk) -> None:
    try:
        disk.sync_folder(folder)
    except OSError as error:
        raise _explain(error) from error


def find_free_name(part: PartFile, first: int) -> tuple[Path, int]:
    """The next final name that is free now, and its number. Creates nothing."""
    number = first
    while True:
        target = part.path.parent / numbered_name(part.wanted_name, number)
        if not os.path.lexists(target):
            return target, number
        number += 1


def move_to_free_name(part: PartFile, target: Path, disk: Disk) -> bool:
    """False if somebody took the name meanwhile. That file is not touched."""
    try:
        return disk.move_to_free_name(part.path, target)
    except OSError as error:
        if error.errno == errno.ENOTSUP:
            raise StorageError(
                "The download is complete, but this drive cannot rename a file without "
                "a risk of replacing another one. It is kept as "
                f"{clean(str(part.path))}"
            ) from error
        raise _explain(error) from error


def remove_second_name(part: Path, final: Path) -> None:
    """A kill can leave one file with both names. Only then is the old one removed."""
    try:
        if part.exists() and os.path.samestat(part.lstat(), final.lstat()):
            part.unlink()
    except OSError as error:
        raise _explain(error) from error


async def _in_thread[**P, T](
    function: Callable[P, T], *args: P.args, **kwargs: P.kwargs
) -> T:
    return await finish_first(
        asyncio.create_task(asyncio.to_thread(function, *args, **kwargs))
    )


@asynccontextmanager
async def open_part_file(
    get: Callable[[], PartFile],
    disk: Disk,
    remember: Callable[[PartFile], Awaitable[None]],
) -> AsyncIterator[PartFile]:
    """Create or reopen the part file with `get`, and close it at the end.

    It is never deleted here. `remember` records the file. A cancellation waits for
    that, because the user could not find or cancel a file that no record knows.
    """

    async def open_and_record() -> PartFile:
        part = await asyncio.to_thread(get)
        try:
            await asyncio.to_thread(sync_folder, part.path.parent, disk)
            await remember(part)
        except BaseException:
            await asyncio.to_thread(os.close, part.descriptor)
            raise
        return part

    creating = asyncio.create_task(open_and_record())
    try:
        part = await finish_first(creating)
    except asyncio.CancelledError:
        if creating.exception() is None:
            await _in_thread(os.close, creating.result().descriptor)
        raise
    try:
        yield part
    finally:
        await _in_thread(os.close, part.descriptor)


def parse_checksum(text: str) -> Checksum:
    """`sha256:<hex>`, or only the hex digits for SHA-256."""
    algorithm, colon, digest = text.strip().lower().rpartition(":")
    algorithm = algorithm if colon else "sha256"
    length = CHECKSUM_LENGTHS.get(algorithm)
    if length is None:
        raise ValueError(f"use one of: {', '.join(CHECKSUM_LENGTHS)}")
    if len(digest) != length or not set(digest) <= set("0123456789abcdef"):
        raise ValueError(f"a {algorithm} checksum has {length} hexadecimal digits")
    return Checksum(algorithm, digest)


async def read_fingerprint(
    part: PartFile,
    expected: Checksum | None,
    disk: Disk,
    on_progress: Callable[[int], None],
) -> str:
    """Read the whole file once, and give its SHA-256. Refuse a wrong checksum.

    It has a thread of its own with a low priority. Other downloads then never wait
    for it, neither for a free thread nor for the processor. It reads in steps, so that
    Ctrl+C does not have to wait for a large file.
    """
    names = {"sha256"} | ({expected.algorithm} if expected else set())
    digests = {name: hashlib.new(name, usedforsecurity=False) for name in names}

    def add(offset: int) -> int:
        data = os.pread(part.descriptor, _HASH_STEP, offset)
        for digest in digests.values():
            digest.update(data)
        return len(data)

    offset = 0
    try:
        with ThreadPoolExecutor(1, "splice-read", disk.lower_priority) as thread:
            while count := await _in_thread_of(thread, add, offset):
                offset += count
                on_progress(offset)
    except OSError as error:
        raise _explain(error) from error
    if expected is not None:
        _compare(expected, digests[expected.algorithm].hexdigest())
    return digests["sha256"].hexdigest()


async def _in_thread_of[T](
    executor: ThreadPoolExecutor, work: Callable[[int], T], value: int
) -> T:
    async def submit() -> T:
        return await asyncio.get_running_loop().run_in_executor(executor, work, value)

    return await finish_first(asyncio.create_task(submit()))


def _compare(expected: Checksum, found: str) -> None:
    if found != expected.digest:
        raise ChecksumMismatchError(
            f"The {expected.algorithm} checksum is wrong, so this is not the file "
            f"you expected.\n  Expected: {expected.digest}\n"
            f"  Found:    {found}"
        )
