"""What the store remembers."""

from dataclasses import dataclass
from datetime import date
from pathlib import Path

from downloader.engine.models import DownloadRequest, FileVersion
from downloader.engine.states import DownloadState
from downloader.netif.models import NetworkType


@dataclass(frozen=True, slots=True)
class PartRecord:
    """The file that a download writes to, as it was when it was created."""

    path: Path
    # Another file at the same path has another inode.
    inode: int
    wanted_name: str
    version: FileVersion
    # None if the server cannot send parts, so nothing can be resumed.
    piece_size: int | None


@dataclass(frozen=True, slots=True)
class DownloadRecord:
    id: int
    created_at: str
    state: DownloadState
    # Why it failed.
    error: str | None
    request: DownloadRequest
    # None until the link check has found a file.
    part: PartRecord | None
    # The name of the finished file. Set just before the part file is renamed.
    final_path: Path | None = None


@dataclass(frozen=True, slots=True)
class Usage:
    """What one network did for one download on one day, or an addition to that."""

    network: str
    type: NetworkType
    # The local date, because data limits follow the user's calendar.
    day: date
    bytes_used: int = 0
    saved_bytes: int = 0
    check_bytes: int = 0
    pieces: int = 0
    seconds: float = 0.0
