"""The Linux way to make files safe."""

import errno
import os
from pathlib import Path

from downloader.engine.local import LocalSystem
from downloader.store.locks_linux import FileLocks


class LinuxDisk:
    def sync_data(self, descriptor: int) -> None:
        # Unlike fsync, this skips details such as the time of the last change.
        os.fdatasync(descriptor)

    def sync_folder(self, folder: Path) -> None:
        descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            os.fsync(descriptor)
        except OSError as error:
            # Some file systems cannot do this for folders. That is no failure.
            if error.errno != errno.EINVAL:
                raise
        finally:
            os.close(descriptor)


def linux_system(state_folder: Path) -> LocalSystem:
    return LocalSystem(state_folder, FileLocks(state_folder / "locks"), LinuxDisk())
