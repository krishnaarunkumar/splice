"""Splitting a file, and handing out its pieces."""

import asyncio
import itertools

import pytest

from downloader.engine.models import DownloadError, Limits, Piece
from downloader.engine.pieces import (
    KB,
    LARGEST_PIECE,
    MB,
    NORMAL_PIECE,
    SMALLEST_PIECE,
    Attempt,
    PieceBoard,
    PieceProgress,
    ShownPiece,
    ShownState,
    choose_piece_size,
    show_saved,
    split_file,
)
from downloader.store.models import UNKNOWN_NETWORK

LIMITS = Limits(piece_failures=3, duplicate_after=0)


def board(count: int = 1, *networks: int) -> PieceBoard:
    return PieceBoard(split_file(count * 10, 10), LIMITS, lambda: set(networks))


async def take(pieces: PieceBoard, network: int, speed: float = 0) -> Attempt:
    async with asyncio.timeout(1):
        return await pieces.next_attempt(network, speed)


async def nothing_for(pieces: PieceBoard, network: int, speed: float = 0) -> bool:
    try:
        async with asyncio.timeout(0.25):
            await pieces.next_attempt(network, speed)
    except TimeoutError:
        return True
    return False


@pytest.mark.parametrize(
    ("file_size", "expected"),
    [
        (1, SMALLEST_PIECE),
        (8 * MB, MB),
        (100 * MB, NORMAL_PIECE),
        (30_000 * MB, NORMAL_PIECE),
        (60_000 * MB, 6 * MB),
        (10_000_000 * MB, LARGEST_PIECE),
    ],
)
def test_piece_size_fits_the_file(file_size: int, expected: int) -> None:
    assert choose_piece_size(file_size, connections=2) == expected


@pytest.mark.parametrize("size", [1, 9, 10, 11, 1000 * KB + 1])
def test_pieces_cover_the_file_exactly(size: int) -> None:
    pieces = split_file(size, 10)
    assert pieces[0].start == 0
    assert pieces[-1].last == size - 1
    for before, after in itertools.pairwise(pieces):
        assert after.start == before.last + 1


async def test_released_piece_can_be_taken_again() -> None:
    pieces = board()
    attempt = await take(pieces, 1)
    assert await nothing_for(pieces, 1)
    pieces.release(attempt)
    assert (await take(pieces, 1)).piece == attempt.piece


async def test_only_one_of_two_results_is_accepted() -> None:
    pieces = board()
    slow = await take(pieces, 2)
    fast = await take(pieces, 1, speed=1000)
    assert fast.piece == slow.piece
    assert pieces.claim(fast)
    assert slow.superseded
    assert not pieces.claim(slow)
    pieces.release(slow)
    pieces.written(fast)
    pieces.release(fast)
    assert not pieces.finished.is_set()  # not yet safe from a power cut
    pieces.finish(fast.piece)
    assert pieces.finished.is_set()
    assert pieces.done_bytes == 10
    assert await nothing_for(pieces, 2)


async def test_unwritten_piece_goes_back_after_its_rival_left() -> None:
    pieces = board()
    slow = await take(pieces, 2)
    fast = await take(pieces, 1, speed=1000)
    assert pieces.claim(fast)
    pieces.release(fast)
    pieces.release(slow)
    assert (await take(pieces, 2)).piece == fast.piece
    # It was put back once, not twice.
    assert await nothing_for(pieces, 2)


async def test_no_duplicate_on_the_same_or_a_slower_network() -> None:
    pieces = board()
    attempt = await take(pieces, 1)
    assert await nothing_for(pieces, 1, speed=1000)
    attempt.received = 9
    assert await nothing_for(pieces, 2, speed=0.001)


async def test_failed_piece_moves_to_another_working_network() -> None:
    pieces = board(1, 1, 2)
    attempt = await take(pieces, 1)
    pieces.avoid(attempt)
    pieces.release(attempt)
    assert await nothing_for(pieces, 1)
    assert (await take(pieces, 2)).network == 2


async def test_failed_piece_stays_when_no_other_network_works() -> None:
    pieces = board(1, 1)
    attempt = await take(pieces, 1)
    pieces.avoid(attempt)
    pieces.release(attempt)
    assert (await take(pieces, 1)).network == 1


async def test_giving_up_needs_every_working_network() -> None:
    pieces = board(1, 1, 2)
    first = await take(pieces, 1)
    pieces.avoid(first)
    for _ in range(5):
        pieces.count_failure(first.piece)
    pieces.release(first)
    second = await take(pieces, 2)
    pieces.avoid(second)
    with pytest.raises(DownloadError, match="failed 6 times"):
        pieces.count_failure(second.piece)


async def test_cancelled_wait_loses_no_piece() -> None:
    pieces = board()
    held = await take(pieces, 1)
    waiting = asyncio.create_task(pieces.next_attempt(2, 0))
    await asyncio.sleep(0)
    pieces.release(held)
    waiting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    assert (await take(pieces, 1)).piece == Piece(0, 0, 10)


async def test_piece_map() -> None:
    pieces = PieceBoard(
        split_file(50, 10), LIMITS, lambda: {1, 2}, {0: 7, 1: UNKNOWN_NETWORK}
    )
    slow, taken = await take(pieces, 2), await take(pieces, 1)
    fetching, saving = ShownState.FETCHING, ShownState.SAVING
    done, waiting = ShownState.DONE, ShownPiece(ShownState.WAITING)
    assert pieces.show() == [
        ShownPiece(done, 7),
        ShownPiece(done, UNKNOWN_NETWORK),
        ShownPiece(fetching, 2),
        ShownPiece(fetching, 1),
        waiting,
    ]
    pieces.release(taken)
    last = await take(pieces, 1)
    assert last.piece.index == 4
    fast = await take(pieces, 1)
    assert fast.piece.index == 3
    assert pieces.claim(fast)
    pieces.written(fast)
    assert pieces.show()[2:] == [
        ShownPiece(fetching, 2),
        ShownPiece(saving, 1),
        ShownPiece(fetching, 1),
    ]
    pieces.finish(fast.piece)
    pieces.release(slow)
    assert pieces.show()[2:4] == [waiting, ShownPiece(done, 1)]


async def test_piece_map_shows_who_won() -> None:
    pieces = board()
    slow = await take(pieces, 2)
    fast = await take(pieces, 1, speed=1000)
    # Both fetch it. The first one is shown until the other one delivers it.
    assert pieces.show() == [ShownPiece(ShownState.FETCHING, 2)]
    assert pieces.claim(fast)
    pieces.release(slow)
    assert pieces.show() == [ShownPiece(ShownState.SAVING, 1)]


def test_piece_map_of_a_stopped_download() -> None:
    assert show_saved(3, {1: 4}) == [
        ShownPiece(ShownState.WAITING),
        ShownPiece(ShownState.DONE, 4),
        ShownPiece(ShownState.WAITING),
    ]


async def test_progress_inside_a_piece() -> None:
    pieces = board(2)
    slow, other = await take(pieces, 2), await take(pieces, 1)
    assert pieces.fetching() == [PieceProgress(0, 2, 0), PieceProgress(1, 1, 0)]
    slow.received = 4
    pieces.release(other)
    assert pieces.fetching() == [PieceProgress(0, 2, 4)]


async def test_progress_of_two_networks_that_race() -> None:
    pieces = board()
    slow = await take(pieces, 2)
    slow.received = 4
    fast = await take(pieces, 1, speed=1000)
    # More than was asked for is a broken reply, not more progress.
    fast.received = 12
    assert pieces.fetching() == [PieceProgress(0, 1, 10), PieceProgress(0, 2, 4)]
    assert pieces.claim(fast)
    # Complete, but not safe yet. That is a state of the piece, and not progress.
    assert pieces.fetching() == []
    pieces.release(slow)
    pieces.release(fast)
    assert pieces.show() == [ShownPiece(ShownState.WAITING)]
