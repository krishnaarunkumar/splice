"""The Linux way to make files safe."""

import errno
import os
import threading
from pathlib import Path

from downloader.engine.local import LocalSystem
from downloader.store.locks_linux import FileLocks

# 0 is normal and 19 is the lowest. Idle processors are still used in full.
_LOW_PRIORITY = 19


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

    def lower_priority(self) -> None:
        # Linux gives every thread its own priority. Some disk schedulers follow it too.
        thread = threading.get_native_id()
        now = os.getpriority(os.PRIO_PROCESS, thread)
        # The user may have started Splice with `nice`. Going back up is not allowed.
        os.setpriority(os.PRIO_PROCESS, thread, max(now, _LOW_PRIORITY))


def linux_system(state_folder: Path) -> LocalSystem:
    return LocalSystem(state_folder, FileLocks(state_folder / "locks"), LinuxDisk())
