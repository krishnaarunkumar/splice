"""What the store remembers."""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from pathlib import Path

from downloader.engine.models import DownloadRequest, ErrorCode, FileVersion
from downloader.engine.states import DownloadState
from downloader.netif.models import NetworkIdentity, NetworkType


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


class ChecksumResult(StrEnum):
    MATCHES = "matches"
    WRONG = "wrong"
    NOT_GIVEN = "not_given"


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
    # None for errors that were recorded before there were codes.
    error_code: ErrorCode | None = None
    # Of the whole file. Recorded just before the file gets its final name.
    sha256: str | None = None
    # None until the file was read to its end.
    checksum_result: ChecksumResult | None = None
    completed_at: str | None = None


# In place of a network's number, for pieces saved before networks were recorded.
UNKNOWN_NETWORK = 0


@dataclass(frozen=True, slots=True)
class NetworkRecord:
    """A phone, Wi-Fi or adapter that was used at least once."""

    id: int
    identity: NetworkIdentity
    # Its interface when it was last seen.
    name: str
    type: NetworkType
    # Saved, but nothing stops at this limit before milestone 7.
    daily_limit: int | None = None


# As many as the dashboard has. Grey is not one of them: it means "nobody knows".
COLORS = 6


@dataclass(frozen=True, slots=True)
class Seat:
    """How one download shows a network. It never changes while that download exists."""

    # Counts from 1, in the order in which the networks joined.
    number: int
    # Every look is another one: first each plain colour, then each with a pattern.
    look: int

    @property
    def color(self) -> int:
        return self.look % COLORS

    @property
    def pattern(self) -> int:
        """0 is plain glass."""
        return self.look // COLORS


@dataclass(frozen=True, slots=True)
class Usage:
    """What one network did for one download on one day, or an addition to that."""

    # The number of its NetworkRecord.
    network: int
    # The local date, because data limits follow the user's calendar.
    day: date
    bytes_used: int = 0
    saved_bytes: int = 0
    check_bytes: int = 0
    pieces: int = 0
    seconds: float = 0.0
