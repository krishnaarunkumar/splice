"""The data that the download engine works with."""

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from downloader.probe.models import CheckLimits, FileInfo

MOST_CONNECTIONS = 16


class ErrorCode(StrEnum):
    """What went wrong, for programs. The command line and the dashboard choose
    their own next step for each one. Codes are stored, so never rename them."""

    UNEXPECTED = "unexpected"
    DATABASE = "database"
    SYSTEM = "system"
    STOPPING = "stopping"
    # About one download or network that the user named.
    NOT_FOUND = "not_found"
    IN_USE = "in_use"
    ALREADY_RUNNING = "already_running"
    MUST_PAUSE = "must_pause"
    ALREADY_COMPLETE = "already_complete"
    ALREADY_CANCELLED = "already_cancelled"
    # The file is complete, but a kill came before that was recorded.
    RECORD_IS_OLD = "record_is_old"
    USE_RESUME = "use_resume"
    USE_RETRY = "use_retry"
    MUST_CANCEL = "must_cancel"
    NOTHING_TO_CONTINUE = "nothing_to_continue"
    # About the networks, the link and the server.
    DOWNLOAD_FAILED = "download_failed"
    NOT_CONNECTED = "not_connected"
    LINK_REFUSED = "link_refused"
    NEW_LINK_REFUSED = "new_link_refused"
    FILE_CHANGED = "file_changed"
    # About the file on this computer.
    STORAGE = "storage"
    WRONG_CHECKSUM = "wrong_checksum"
    # Continuing could give a broken file.
    CANNOT_CONTINUE = "cannot_continue"
    PART_MAY_BE_ANOTHER = "part_may_be_another"


class DownloadError(Exception):
    """Ends the whole download. The text is safe to show: it holds no address.

    It also names no command, because the dashboard shows it too.
    """

    code = ErrorCode.DOWNLOAD_FAILED

    def __init__(self, text: str, code: ErrorCode | None = None) -> None:
        super().__init__(text)
        if code is not None:
            self.code = code


class RemoteFileChangedError(DownloadError):
    """The server now offers another file, so new parts would not fit."""

    code = ErrorCode.FILE_CHANGED

    def __init__(self, difference: str) -> None:
        super().__init__(
            f"The file on the server changed during the download ({difference}). "
            f"Parts of two files do not fit together, so it cannot be continued."
        )


@dataclass(frozen=True, slots=True)
class Piece:
    index: int
    start: int
    size: int

    @property
    def last(self) -> int:
        """The last byte itself, as HTTP ranges count it."""
        return self.start + self.size - 1


@dataclass(frozen=True, slots=True)
class FileVersion:
    """What tells one version of a remote file from another."""

    size: int | None
    # Only a strong one. A weak ETag does not promise identical bytes.
    etag: str | None
    last_modified: str | None

    @classmethod
    def of(cls, file: FileInfo) -> FileVersion:
        return cls(file.size, file.strong_etag, file.last_modified)

    def difference(self, other: FileVersion) -> str | None:
        """Say what differs, or None. A missing value is no proof of a change."""
        if self.size is not None and other.size not in (None, self.size):
            return "its size is different"
        if self.etag and other.etag:
            return "its ETag is different" if self.etag != other.etag else None
        if (
            self.last_modified
            and other.last_modified
            and self.last_modified != other.last_modified
        ):
            return "its Last-Modified date is different"
        return None


@dataclass(frozen=True, slots=True)
class Checksum:
    algorithm: str
    digest: str


@dataclass(frozen=True, slots=True)
class DownloadRequest:
    url: str
    folder: Path
    # None means every network.
    networks: tuple[str, ...] | None = None
    connections: int = 2
    checksum: Checksum | None = None


@dataclass(frozen=True, slots=True)
class Limits:
    """Every waiting time and limit in one place, so that tests can be quick."""

    # No data at all for this long means that the connection is stuck.
    stall_seconds: float = 15.0
    # A trickle is stuck too: fewer bytes than this per second, for this long.
    slow_seconds: float = 30.0
    slow_bytes_per_second: int = 1024
    first_wait: float = 1.0
    longest_wait: float = 30.0
    # Failures in a row before a network leaves, and when it is checked again.
    network_failures: int = 6
    recheck_seconds: float = 30.0
    piece_failures: int = 10
    no_network_seconds: float = 60.0
    poll_seconds: float = 1.0
    # For asking the link again during the download.
    check_seconds: float = 15.0
    # A network that is left behind keeps trying while the others download.
    link_check: CheckLimits = field(
        default_factory=lambda: CheckLimits(grace_seconds=3.0)
    )
    # How often data usage is saved. A kill loses at most this much of the count.
    usage_seconds: float = 3.0
    # How long a piece must run before another network may fetch it as well.
    duplicate_after: float = 1.0
