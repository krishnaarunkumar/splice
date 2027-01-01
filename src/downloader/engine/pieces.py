"""Which piece is fetched by whom. All of this runs in the event loop."""

import asyncio
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum, IntEnum, auto

from downloader.engine.models import DownloadError, Limits, Piece

KB = 1024
MB = 1024 * KB
SMALLEST_PIECE = 256 * KB
NORMAL_PIECE = 4 * MB
LARGEST_PIECE = 16 * MB
# Small files: enough pieces that a fast network can take several.
PIECES_PER_CONNECTION = 4
# Large files: more pieces than this only add requests.
MANY_PIECES = 10_000
# How often an idle worker looks for a piece that is stuck on a slow network.
IDLE_SECONDS = 0.1


def choose_piece_size(file_size: int, connections: int) -> int:
    """4 MB, unless the file is so small or so large that another size is better."""
    if file_size > NORMAL_PIECE * MANY_PIECES:
        megabytes = -(-file_size // (MANY_PIECES * MB))
        return min(megabytes * MB, LARGEST_PIECE)
    wanted = file_size // (max(connections, 1) * PIECES_PER_CONNECTION)
    return min(max(wanted, SMALLEST_PIECE), NORMAL_PIECE)


def split_file(file_size: int, piece_size: int) -> list[Piece]:
    return [
        Piece(index, start, min(piece_size, file_size - start))
        for index, start in enumerate(range(0, file_size, piece_size))
    ]


class PieceState(Enum):
    WAITING = auto()
    FETCHING = auto()
    WRITING = auto()
    # In the file, but not yet safe from a power cut.
    WRITTEN = auto()
    DONE = auto()


class ShownState(IntEnum):
    """What the piece map shows. The numbers are part of the API."""

    WAITING = 0
    FETCHING = 1
    SAVING = 2
    DONE = 3


_SHOWN = {
    PieceState.WAITING: ShownState.WAITING,
    PieceState.FETCHING: ShownState.FETCHING,
    PieceState.WRITING: ShownState.SAVING,
    PieceState.WRITTEN: ShownState.SAVING,
    PieceState.DONE: ShownState.DONE,
}


@dataclass(frozen=True, slots=True)
class ShownPiece:
    state: ShownState
    # The number of the network that fetches or fetched it. None while it waits.
    network: int | None = None


@dataclass(frozen=True, slots=True)
class PieceProgress:
    """How much one network has received of a piece that is not complete yet."""

    piece: int
    network: int
    received: int


@dataclass(frozen=True, slots=True)
class PieceMap:
    """All pieces of a download at one moment."""

    pieces: list[ShownPiece] = field(default_factory=list)
    # The last piece can be smaller. None if the file is not downloaded in pieces.
    piece_size: int | None = None
    # Two entries for a piece that two networks race for.
    fetching: list[PieceProgress] = field(default_factory=list)


def show_saved(count: int, completed: Mapping[int, int]) -> list[ShownPiece]:
    """The pieces of a download that is not running, from what is recorded."""
    return [
        ShownPiece(ShownState.DONE, completed[index])
        if index in completed
        else ShownPiece(ShownState.WAITING)
        for index in range(count)
    ]


@dataclass(eq=False, slots=True)
class Attempt:
    """One worker fetching one piece."""

    piece: Piece
    network: int
    started: float
    received: int = 0
    # Another worker delivered the piece first, so this result is not wanted.
    superseded: bool = False
    # The running time limit of the request. Ending it early stops the request.
    timer: asyncio.Timeout | None = None

    def stop(self) -> None:
        self.superseded = True
        if self.timer is not None and not self.timer.expired():
            self.timer.reschedule(asyncio.get_running_loop().time())

    def seconds_left(self, now: float) -> float:
        """An estimate from the speed so far; endless if nothing arrived."""
        if not self.received:
            return float("inf")
        speed = self.received / max(now - self.started, 0.001)
        return (self.piece.size - self.received) / speed


@dataclass(slots=True)
class _Record:
    state: PieceState = PieceState.WAITING
    attempts: list[Attempt] = field(default_factory=list)
    failures: int = 0
    failed_on: set[int] = field(default_factory=set)
    # Whose data is used, once that is decided.
    network: int | None = None


def _show(record: _Record) -> ShownPiece:
    network = record.network
    if record.state is PieceState.FETCHING:
        # Two networks may fetch it at the end. The first one is shown.
        network = next(item.network for item in record.attempts if not item.superseded)
    return ShownPiece(_SHOWN[record.state], network)


class PieceBoard:
    """Hands out pieces and accepts each one exactly once.

    No method changes a piece across an `await`, so no lock is needed: the event
    loop cannot switch to another worker in the middle of a change.
    """

    def __init__(
        self,
        pieces: Sequence[Piece],
        limits: Limits,
        working_networks: Callable[[], set[int]],
        completed: Mapping[int, int] | None = None,
    ) -> None:
        self._limits = limits
        self._working_networks = working_networks
        self._records = {piece: _Record() for piece in pieces}
        self._active: list[Attempt] = []
        self._queue: asyncio.Queue[Piece] = asyncio.Queue()
        self.total_bytes = sum(piece.size for piece in pieces)
        self.done_bytes = 0
        self._left = len(pieces)
        self.finished = asyncio.Event()
        completed = completed or {}
        for piece in pieces:
            if piece.index in completed:
                # An earlier run already recorded it.
                self._records[piece].network = completed[piece.index]
                self.finish(piece)
            else:
                self._queue.put_nowait(piece)

    def show(self) -> list[ShownPiece]:
        """Every piece in order, for the piece map."""
        return [_show(record) for record in self._records.values()]

    def fetching(self) -> list[PieceProgress]:
        """Only what really arrived. A piece leaves this list before it is written."""
        running = [
            PieceProgress(
                item.piece.index,
                item.network,
                # A server that sends too much is noticed only after the last chunk.
                min(item.received, item.piece.size),
            )
            for item in self._active
            if not item.superseded
            and self._records[item.piece].state is PieceState.FETCHING
        ]
        return sorted(running, key=lambda item: (item.piece, item.network))

    async def next_attempt(self, network: int, connection_speed: float) -> Attempt:
        """Wait for a piece that this network should fetch."""
        while True:
            piece = self._take_waiting(network) or self._find_stuck(
                network, connection_speed
            )
            if piece is not None:
                attempt = Attempt(piece, network, time.monotonic())
                record = self._records[piece]
                record.state = PieceState.FETCHING
                record.attempts.append(attempt)
                self._active.append(attempt)
                return attempt
            await self._wait_for_work()

    def _take_waiting(self, network: int) -> Piece | None:
        for _ in range(self._queue.qsize()):
            piece = self._queue.get_nowait()
            record = self._records[piece]
            if network in record.failed_on and self._untried_networks(record):
                self._queue.put_nowait(piece)
                continue
            return piece
        return None

    def _untried_networks(self, record: _Record) -> set[int]:
        return self._working_networks() - record.failed_on

    def _find_stuck(self, network: int, connection_speed: float) -> Piece | None:
        """The piece that a slower network would finish last, if we are quicker."""
        now = time.monotonic()
        found: Piece | None = None
        longest = 0.0
        if connection_speed <= 0:
            return None
        for other in self._active:
            piece = other.piece
            record = self._records[piece]
            if record.state is not PieceState.FETCHING or len(record.attempts) != 1:
                continue
            left = other.seconds_left(now)
            if (
                other.network != network
                and now - other.started >= self._limits.duplicate_after
                and left > piece.size / connection_speed
                and left > longest
            ):
                found, longest = piece, left
        return found

    async def _wait_for_work(self) -> None:
        if not self._queue.empty():
            # What waits is meant for another network.
            await asyncio.sleep(IDLE_SECONDS)
            return
        try:
            async with asyncio.timeout(IDLE_SECONDS):
                piece = await self._queue.get()
        except TimeoutError:
            return
        # Back at once: _take_waiting() decides whether this network may have it.
        self._queue.put_nowait(piece)

    def claim(self, attempt: Attempt) -> bool:
        """True for exactly one attempt per piece. Only that one may write."""
        record = self._records[attempt.piece]
        if record.state is not PieceState.FETCHING:
            return False
        record.state = PieceState.WRITING
        record.network = attempt.network
        for other in record.attempts:
            if other is not attempt:
                other.stop()
        return True

    def written(self, attempt: Attempt) -> None:
        """The claimed piece is in the file. Nobody has to fetch it again."""
        self._records[attempt.piece].state = PieceState.WRITTEN

    def finish(self, piece: Piece) -> None:
        """The written piece is safely on disk and recorded."""
        self._records[piece].state = PieceState.DONE
        self.done_bytes += piece.size
        self._left -= 1
        if self._left == 0:
            self.finished.set()

    def release(self, attempt: Attempt) -> None:
        """Every attempt ends here. A piece that is not done goes back."""
        record = self._records[attempt.piece]
        record.attempts.remove(attempt)
        self._active.remove(attempt)
        unwritten = record.state is PieceState.WRITING and not attempt.superseded
        if unwritten or (record.state is PieceState.FETCHING and not record.attempts):
            record.state, record.network = PieceState.WAITING, None
            self._queue.put_nowait(attempt.piece)

    def avoid(self, attempt: Attempt) -> None:
        """Let another working network try this piece next."""
        self._records[attempt.piece].failed_on.add(attempt.network)

    def count_failure(self, piece: Piece) -> None:
        """Call only for failures that say something about the piece itself."""
        record = self._records[piece]
        record.failures += 1
        if (
            record.failures >= self._limits.piece_failures
            and record.state in (PieceState.WAITING, PieceState.FETCHING)
            and not self._untried_networks(record)
        ):
            raise DownloadError(
                f"One part of the file failed {record.failures} times, on every "
                f"working network. The server may have a problem; try again later."
            )
