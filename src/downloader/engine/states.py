"""The states of a download, and which changes between them make sense."""

from enum import StrEnum


class DownloadState(StrEnum):
    QUEUED = "queued"
    CHECKING = "checking"
    DOWNLOADING = "downloading"
    PAUSED = "paused"
    WAITING_FOR_NETWORK = "waiting_for_network"
    VERIFYING = "verifying"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


_S = DownloadState
# A running program is behind these. After a kill they are no longer true.
RUNNING_STATES = frozenset(
    {_S.CHECKING, _S.DOWNLOADING, _S.WAITING_FOR_NETWORK, _S.VERIFYING}
)
# Nothing is left to do. The dashboard shows these as the history.
FINISHED_STATES = frozenset({_S.COMPLETED, _S.CANCELLED})
_STOPPED = frozenset({_S.PAUSED, _S.FAILED, _S.CANCELLED})

_ALLOWED: dict[DownloadState, frozenset[DownloadState]] = {
    _S.QUEUED: _STOPPED | {_S.CHECKING},
    _S.CHECKING: _STOPPED | {_S.DOWNLOADING, _S.WAITING_FOR_NETWORK},
    # COMPLETED follows only after a kill, if the file already has its final name.
    _S.DOWNLOADING: _STOPPED | {_S.WAITING_FOR_NETWORK, _S.VERIFYING, _S.COMPLETED},
    _S.WAITING_FOR_NETWORK: _STOPPED | {_S.CHECKING, _S.DOWNLOADING},
    _S.VERIFYING: _STOPPED | {_S.COMPLETED},
    _S.PAUSED: frozenset({_S.QUEUED, _S.CANCELLED}),
    _S.FAILED: frozenset({_S.QUEUED, _S.CANCELLED}),
    _S.CANCELLED: frozenset({_S.QUEUED}),
    _S.COMPLETED: frozenset(),
}


class InvalidStateChangeError(Exception):
    def __init__(self, old: DownloadState, new: DownloadState) -> None:
        super().__init__(f"A download cannot go from {old} to {new}.")
        self.old = old
        self.new = new


def can_change(old: DownloadState, new: DownloadState) -> bool:
    return new in _ALLOWED[old]


def check_change(old: DownloadState, new: DownloadState) -> None:
    if not can_change(old, new):
        raise InvalidStateChangeError(old, new)
