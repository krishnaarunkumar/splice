"""Runs a real download in its own process, and kills it at one step of finishing.

Usage: kill_steps.py <get | resume> <link | 1> <folder> <state folder> <rename | link>
                     <before | after> <step>
"""

import errno
import functools
import os
import signal
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from link_fakes import networks

from downloader.engine import local_linux
from downloader.engine.command import run_get
from downloader.engine.local_linux import LinuxDisk, linux_system
from downloader.engine.manage import run_continue
from downloader.engine.models import DownloadRequest
from downloader.engine.states import DownloadState
from downloader.store.downloads import DownloadStore

# In their order. Each run prints its steps, and the test compares them with these.
START = ("verifying", "read", "sync file", "record name")
END = ("sync folder", "complete")
STEPS = {
    "rename": (*START, "rename", *END),
    "link": (*START, "link", "remove old name", *END),
}


class Killer:
    def __init__(self, moment: str, step: str, *, active: bool) -> None:
        self._target = (moment, step)
        # A new download syncs files earlier too. Those are other steps.
        self._active = active
        self._last = ""

    def _reach(self, moment: str, step: str) -> None:
        if (moment, step) == self._target:
            os.kill(os.getpid(), signal.SIGKILL)

    def watch(self, owner: Any, name: str, step: str) -> None:
        """Replace a function with one that can be killed just before and after it."""
        real = getattr(owner, name)

        @functools.wraps(real)
        def watched(*args: Any, **kwargs: Any) -> Any:
            if not self._active:
                return real(*args, **kwargs)
            self._begin(step)
            result = real(*args, **kwargs)
            self._reach("after", step)
            return result

        setattr(owner, name, watched)

    def watch_async(self, owner: Any, name: str, step: Callable[..., str]) -> None:
        real = getattr(owner, name)

        @functools.wraps(real)
        async def watched(*args: Any, **kwargs: Any) -> Any:
            found = step(*args)
            self._active = self._active or found == "verifying"
            if not self._active or not found:
                return await real(*args, **kwargs)
            self._begin(found)
            result = await real(*args, **kwargs)
            self._reach("after", found)
            return result

        setattr(owner, name, watched)

    def _begin(self, step: str) -> None:
        # The file is read in several parts.
        if step != self._last:
            print("step:", step, flush=True)
        self._last = step
        self._reach("before", step)


def state_step(_: object, __: int, state: DownloadState, *___: object) -> str:
    return "verifying" if state is DownloadState.VERIFYING else ""


def no_safe_rename(source: Path, target: Path) -> None:
    """Like a drive that does not know RENAME_NOREPLACE."""
    raise OSError(errno.EINVAL, "Invalid argument")


def main() -> int:
    action, link, folder, state, way, moment, step = sys.argv[1:]
    killer = Killer(moment, step, active=action == "resume")
    killer.watch_async(DownloadStore, "change_state", state_step)
    killer.watch_async(DownloadStore, "set_final_path", lambda *_: "record name")
    killer.watch_async(DownloadStore, "complete", lambda *_: "complete")
    killer.watch(os, "pread", "read")
    killer.watch(LinuxDisk, "sync_data", "sync file")
    killer.watch(LinuxDisk, "sync_folder", "sync folder")
    if way == "link":
        local_linux._rename_to_free_name = no_safe_rename
        killer.watch(os, "link", "link")
        killer.watch(os, "unlink", "remove old name")
    else:
        killer.watch(local_linux, "_rename_to_free_name", "rename")
    local = linux_system(Path(state))
    if action == "get":
        return run_get(networks(1), local, DownloadRequest(link, Path(folder)))
    return run_continue(networks(1), local, 1, retry=False)


if __name__ == "__main__":
    sys.exit(main())
