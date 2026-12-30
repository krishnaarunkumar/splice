"""The file on disk. Functions that are not `async` block: run them in a thread."""

import asyncio
import errno
import hashlib
import os
import shutil
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from downloader.engine.local import Disk
from downloader.engine.models import Checksum, DownloadError
from downloader.engine.tasks import finish_first
from downloader.probe.headers import NAME_BYTES, shorten

PART_SUFFIX = ".part"
# Room for ".part" and a number such as " (123)".
_LONGEST_NAME = NAME_BYTES - 15
_HASH_STEP = 8 * 1024 * 1024
CHECKSUM_LENGTHS = {"sha256": 64, "sha512": 128, "sha1": 40, "md5": 32}


class StorageError(DownloadError):
    """The disk or the folder has a problem. No network can solve that."""


class ChecksumMismatchError(DownloadError):
    pass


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
    try:
        if not folder.is_dir():
            raise StorageError(f"The folder does not exist: {folder}")
        free = shutil.disk_usage(folder).free
        if size is not None and size > free:
            raise StorageError(
                f"Not enough free disk space: the file needs {size:,} bytes and "
                f"{free:,} are free."
            )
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


def reserve_name(part: PartFile) -> Path:
    """Take a free final name with an empty file of our own.

    rename() would silently replace a file that is already there.
    """
    number = 0
    try:
        while True:
            target = part.path.parent / numbered_name(part.wanted_name, number)
            number += 1
            try:
                os.close(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL))
            except FileExistsError:
                continue
            return target
    except OSError as error:
        raise _explain(error) from error


def move_to_reserved(part: PartFile, target: Path) -> None:
    try:
        os.rename(part.path, target)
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
    folder: Path,
    name: str,
    size: int | None,
    disk: Disk,
    remember: Callable[[PartFile], Awaitable[None]],
) -> AsyncIterator[PartFile]:
    """Create the part file and close it at the end. It is never deleted here.

    `remember` records the file. A cancellation waits for that, because the user
    could not find or cancel a file that no record knows.
    """

    async def create() -> PartFile:
        part = await asyncio.to_thread(create_part_file, folder, name, size)
        try:
            await asyncio.to_thread(sync_folder, folder, disk)
            await remember(part)
        except BaseException:
            await asyncio.to_thread(os.close, part.descriptor)
            raise
        return part

    creating = asyncio.create_task(create())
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


async def verify_checksum(part: PartFile, expected: Checksum) -> None:
    """In steps, so that Ctrl+C does not have to wait for a large file."""
    digest = hashlib.new(expected.algorithm, usedforsecurity=False)

    def add(offset: int) -> int:
        data = os.pread(part.descriptor, _HASH_STEP, offset)
        digest.update(data)
        return len(data)

    offset = 0
    try:
        while count := await _in_thread(add, offset):
            offset += count
    except OSError as error:
        raise _explain(error) from error
    if digest.hexdigest() != expected.digest:
        raise ChecksumMismatchError(
            f"The {expected.algorithm} checksum is wrong, so this is not the file "
            f"you expected."
        )
