"""What the engine remembers about one network, also while it is away."""

import time
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass, field
from enum import StrEnum

from downloader.engine.models import Limits
from downloader.engine.stats import NetworkStats
from downloader.netif.models import NetworkInterface
from downloader.store.models import NetworkRecord, Usage


class NetworkStatus(StrEnum):
    CHECKING = "checking"
    DOWNLOADING = "downloading"
    WAITING = "waiting"
    DISCONNECTED = "disconnected"
    STOPPED = "stopped"


# Two members are never equal, so they can be keys of a dictionary.
@dataclass(eq=False, slots=True)
class Member:
    network: NetworkRecord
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

    @property
    def id(self) -> int:
        return self.network.id

    @property
    def name(self) -> str:
        return self.network.name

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


class Members:
    """Every network that takes part in one download, or did so earlier."""

    def __init__(
        self, remember: Callable[[NetworkInterface], Awaitable[NetworkRecord]]
    ) -> None:
        self._remember = remember
        self.all: list[Member] = []

    def restore(self, network: NetworkRecord, usage: Usage) -> None:
        """Add a network of an earlier run. It may have usage on several days."""
        for member in self.all:
            if member.id == network.id:
                break
        else:
            member = Member(network, status=NetworkStatus.DISCONNECTED)
            self.all.append(member)
        member.restore(usage)

    async def find(
        self, interface: NetworkInterface, taken: Collection[Member] = ()
    ) -> Member:
        """The member for a connected network: the earlier one, or a new one.

        A phone on another USB port gets its old member back, and another Wi-Fi on
        the same interface gets a new one. Members in `taken` belong to other
        interfaces: two connected networks can look the same, such as two phones
        whose hotspots have the same name.
        """
        network = await self._remember(interface)
        for member in self.all:
            if member.id == network.id and member not in taken:
                member.network = network
                return member
        member = Member(network)
        self.all.append(member)
        return member


def backoff(failures: int, limits: Limits, spread: float) -> float:
    """1, 2, 4... seconds. The random spread stops workers from retrying together."""
    wait = limits.first_wait * 2.0 ** min(failures - 1, 20)
    return min(wait, limits.longest_wait) * spread
