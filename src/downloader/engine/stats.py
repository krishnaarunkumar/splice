"""Count what each network does. Times come from time.monotonic()."""

import math
import time
from collections.abc import Callable
from dataclasses import dataclass, field

# A higher value gives a calmer, but slower, speed display.
_SMOOTHING_SECONDS = 3.0
# Shorter samples would jump up and down with every arriving chunk.
_SAMPLE_SECONDS = 0.5
# The weight of the newest piece in the usual speed of one connection.
_NEWEST_PIECE = 0.3


class SmoothedSpeed:
    """An exponential moving average in bytes per second."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._sample_start = clock()
        self._sample_bytes = 0
        self._value: float | None = None

    def add(self, count: int) -> None:
        self._sample_bytes += count
        self._update()

    def read(self) -> float:
        # Also counts the time since the last byte, so a stopped network sinks to 0.
        self._update()
        return self._value or 0.0

    def _update(self) -> None:
        now = self._clock()
        elapsed = now - self._sample_start
        if elapsed < _SAMPLE_SECONDS:
            return
        speed = self._sample_bytes / elapsed
        if self._value is None:
            self._value = speed
        else:
            weight = 1 - math.exp(-elapsed / _SMOOTHING_SECONDS)
            self._value += weight * (speed - self._value)
        self._sample_start = now
        self._sample_bytes = 0


@dataclass(slots=True)
class NetworkStats:
    # Every body byte that arrived, also from failed and unwanted pieces.
    bytes_used: int = 0
    # The part of them that is safely in the file.
    saved_bytes: int = 0
    # The part of them that the link check read.
    check_bytes: int = 0
    pieces: int = 0
    # The usual speed of one connection. 0 means that no piece is finished yet.
    connection_speed: float = 0.0
    speed: SmoothedSpeed = field(default_factory=SmoothedSpeed)

    @property
    def extra_bytes(self) -> int:
        """Received, but not in the file: from duplicated and failed requests."""
        return self.bytes_used - self.saved_bytes - self.check_bytes

    def add_check(self, count: int) -> None:
        self.check_bytes += count
        self.add_bytes(count)

    def add_bytes(self, count: int) -> None:
        self.bytes_used += count
        self.speed.add(count)

    def add_saved(self, size: int) -> None:
        """A piece is safely on disk and recorded."""
        self.pieces += 1
        self.saved_bytes += size

    def add_speed(self, size: int, seconds: float) -> None:
        """Learn from a finished piece how fast one connection usually is."""
        speed = size / max(seconds, 0.001)
        if self.connection_speed:
            speed = self.connection_speed + _NEWEST_PIECE * (
                speed - self.connection_speed
            )
        self.connection_speed = speed
