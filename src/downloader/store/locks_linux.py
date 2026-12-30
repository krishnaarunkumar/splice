"""Download locks with flock(). The kernel frees them when a process dies."""

import fcntl
import os
from pathlib import Path

from downloader.store.migrations import StoreError


class FileLock:
    def __init__(self, descriptor: int) -> None:
        self._descriptor = descriptor

    def release(self) -> None:
        """Closing frees the lock. The file stays: deleting it is not safe while
        another process may be about to lock it."""
        os.close(self._descriptor)


class FileLocks:
    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def try_lock(self, download_id: int) -> FileLock | None:
        path = self._folder / f"{download_id}.lock"
        try:
            self._folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
        except OSError as error:
            raise StoreError(
                f"The lock file cannot be used: {error.strerror}."
            ) from error
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(descriptor)
            return None
        except OSError as error:
            os.close(descriptor)
            raise StoreError(f"Locking does not work: {error.strerror}.") from error
        return FileLock(descriptor)
