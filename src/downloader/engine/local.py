"""What Splice needs from this computer, apart from the networks."""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from downloader.store.locks import DownloadLocks


class Disk(Protocol):
    """The sync methods block until the data would survive a power cut."""

    def sync_data(self, descriptor: int) -> None: ...

    def sync_folder(self, folder: Path) -> None:
        """Make new and changed file names in the folder safe."""
        ...

    def lower_priority(self) -> None:
        """Let all other threads go first, from now on. Only for the calling thread."""
        ...


@dataclass(frozen=True, slots=True)
class LocalSystem:
    # Holds the database and the locks, not the downloaded files.
    state_folder: Path
    locks: DownloadLocks
    disk: Disk
