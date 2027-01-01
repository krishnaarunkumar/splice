"""The Linux way to make files safe."""

import ctypes
import errno
import os
import threading
from pathlib import Path

from downloader.engine.local import LocalSystem
from downloader.store.locks_linux import FileLocks

# 0 is normal and 19 is the lowest. Idle processors are still used in full.
_LOW_PRIORITY = 19

# From the Linux headers, because Python has no function for this.
_CURRENT_FOLDER = -100
_RENAME_NOREPLACE = 1
# The drive or the kernel does not know RENAME_NOREPLACE.
_NO_SAFE_RENAME = {errno.EINVAL, errno.ENOSYS, errno.ENOTSUP}
# The drive has no hard links. FAT answers EPERM.
_NO_LINKS = {errno.EPERM, errno.ENOSYS, errno.ENOTSUP}


def _rename_to_free_name(source: Path, target: Path) -> None:
    """One step for the kernel: nobody can take the name in between."""
    library = ctypes.CDLL(None, use_errno=True)
    try:
        rename = library.renameat2
    except AttributeError:
        raise OSError(errno.ENOSYS, "no renameat2") from None
    rename.argtypes = (
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    )
    failed = rename(
        _CURRENT_FOLDER,
        os.fsencode(source),
        _CURRENT_FOLDER,
        os.fsencode(target),
        _RENAME_NOREPLACE,
    )
    if failed:
        number = ctypes.get_errno()
        raise OSError(number, os.strerror(number))


def _link_to_free_name(source: Path, target: Path) -> None:
    """Two steps. Between them, the file has both names."""
    try:
        os.link(source, target)
    except OSError as error:
        if error.errno in _NO_LINKS:
            raise OSError(errno.ENOTSUP, "no safe rename") from error
        raise
    os.unlink(source)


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

    def move_to_free_name(self, source: Path, target: Path) -> bool:
        try:
            try:
                _rename_to_free_name(source, target)
            except OSError as error:
                if error.errno not in _NO_SAFE_RENAME:
                    raise
                _link_to_free_name(source, target)
        except FileExistsError:
            return False
        return True

    def lower_priority(self) -> None:
        # Linux gives every thread its own priority. Some disk schedulers follow it too.
        thread = threading.get_native_id()
        now = os.getpriority(os.PRIO_PROCESS, thread)
        # The user may have started Splice with `nice`. Going back up is not allowed.
        os.setpriority(os.PRIO_PROCESS, thread, max(now, _LOW_PRIORITY))


def linux_system(state_folder: Path) -> LocalSystem:
    return LocalSystem(state_folder, FileLocks(state_folder / "locks"), LinuxDisk())
