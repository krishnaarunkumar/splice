"""What the engine remembers about one network, also while it is away."""

import time
from dataclasses import dataclass, field
from enum import StrEnum

from downloader.engine.models import Limits
from downloader.engine.stats import NetworkStats
from downloader.netif.models import NetworkType
from downloader.store.models import Usage


class NetworkStatus(StrEnum):
    CHECKING = "checking"
    DOWNLOADING = "downloading"
    WAITING = "waiting"
    DISCONNECTED = "disconnected"
    STOPPED = "stopped"


@dataclass(slots=True)
class Member:
    name: str
    type: NetworkType
    stats: NetworkStats = field(default_factory=NetworkStats)
    status: NetworkStatus = NetworkStatus.CHECKING
    # Why it is not downloading.
    note: str | None = None
    # True while its workers run.
    joined: bool = False
    # It may not download this file, so checking again is pointless.
    refused: bool = False
    # Set by Retry-After. Kept when the network leaves, as the server still means it.
    paused_until: float = 0.0
    failures_in_a_row: int = 0
    last_failure: float = 0.0
    _joined_at: float = 0.0
    _earlier_seconds: float = 0.0

    def restore(self, usage: Usage) -> None:
        """Add what an earlier run already recorded."""
        self.stats.bytes_used += usage.bytes_used
        self.stats.saved_bytes += usage.saved_bytes
        self.stats.check_bytes += usage.check_bytes
        self.stats.pieces += usage.pieces
        self._earlier_seconds += usage.seconds

    def join(self) -> None:
        self.joined = True
        self._joined_at = time.monotonic()

    def leave(self) -> None:
        """Safe to call twice: a lost network leaves before its workers end."""
        if self.joined:
            self._earlier_seconds = self.joined_seconds()
            self.joined = False

    def joined_seconds(self) -> float:
        """How long it took part, without the time that it was away."""
        now = time.monotonic() - self._joined_at if self.joined else 0.0
        return self._earlier_seconds + now

    def average_speed(self) -> float:
        seconds = self.joined_seconds()
        return self.stats.bytes_used / seconds if seconds else 0.0

    def is_paused(self) -> bool:
        return self.paused_until > time.monotonic()

    def is_working(self) -> bool:
        return self.joined and not self.failures_in_a_row and not self.is_paused()

    def pause(self, seconds: float) -> None:
        self.paused_until = max(self.paused_until, time.monotonic() + seconds)

    def add_failure(self, started: float) -> int:
        """Count a failed request. Requests that fail together count once, or
        many connections would use up the limit in one short interruption."""
        if started >= self.last_failure or not self.failures_in_a_row:
            self.failures_in_a_row += 1
            self.last_failure = time.monotonic()
        return self.failures_in_a_row

    def refuse(self, note: str) -> None:
        self.refused = True
        self.status = NetworkStatus.STOPPED
        self.note = note


def backoff(failures: int, limits: Limits, spread: float) -> float:
    """1, 2, 4... seconds. The random spread stops workers from retrying together."""
    wait = limits.first_wait * 2.0 ** min(failures - 1, 20)
    return min(wait, limits.longest_wait) * spread
