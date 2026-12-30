import pytest

from downloader.engine.states import (
    DownloadState,
    InvalidStateChangeError,
    can_change,
    check_change,
)

# Written out by hand, so that a wrong edit of the real table is noticed.
ALLOWED = {
    "queued": "checking paused failed cancelled",
    "checking": "downloading waiting_for_network paused failed cancelled",
    "downloading": "waiting_for_network verifying completed paused failed cancelled",
    "waiting_for_network": "checking downloading paused failed cancelled",
    "verifying": "completed paused failed cancelled",
    "paused": "queued cancelled",
    "failed": "queued cancelled",
    "cancelled": "queued",
    "completed": "",
}


@pytest.mark.parametrize("old", DownloadState)
@pytest.mark.parametrize("new", DownloadState)
def test_every_change(old: DownloadState, new: DownloadState) -> None:
    allowed = new.value in ALLOWED[old.value].split()
    assert can_change(old, new) is allowed
    if allowed:
        check_change(old, new)
    else:
        with pytest.raises(InvalidStateChangeError, match=f"from {old} to {new}"):
            check_change(old, new)
