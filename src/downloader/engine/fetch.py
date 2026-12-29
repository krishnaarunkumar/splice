"""Send one request and read its body, with a limit on how long it may stall."""

import asyncio
import time
from collections.abc import AsyncIterator, Callable, Iterator, Mapping
from contextlib import asynccontextmanager, contextmanager

import aiohttp

from downloader.engine.models import FileVersion, Limits
from downloader.engine.pieces import Attempt
from downloader.engine.reply import FailureKind, RequestFailedError, check_piece_reply

CHUNK_SIZE = 64 * 1024


class SupersededError(Exception):
    """Another worker delivered the piece, so this request was stopped."""


@contextmanager
def explained_errors() -> Iterator[None]:
    """Turn network errors into ours. Their texts may hold the address, so only
    the kind of error is kept."""
    try:
        yield
    except (aiohttp.ClientConnectorError, aiohttp.ConnectionTimeoutError) as error:
        raise RequestFailedError(
            FailureKind.NO_CONNECTION, f"No connection ({type(error).__name__})"
        ) from None
    except TimeoutError:
        raise RequestFailedError(
            FailureKind.DROPPED, "The connection stalled"
        ) from None
    except aiohttp.ClientResponseError:
        raise RequestFailedError(
            FailureKind.BAD_REPLY, "The server's reply was not valid HTTP"
        ) from None
    except (aiohttp.ClientError, OSError) as error:
        raise RequestFailedError(
            FailureKind.DROPPED, f"The connection broke ({type(error).__name__})"
        ) from None


class BodyReader:
    """Reads a reply chunk by chunk and moves the time limit along."""

    def __init__(
        self,
        response: aiohttp.ClientResponse,
        timer: asyncio.Timeout,
        limits: Limits,
        count_bytes: Callable[[int], None],
    ) -> None:
        self._response = response
        self._timer = timer
        self._limits = limits
        self._count_bytes = count_bytes
        self._window_start = time.monotonic()
        self._window_bytes = 0

    async def read(self) -> bytes:
        """The next chunk, or nothing at the end of the body."""
        chunk = await self._response.content.read(CHUNK_SIZE)
        if not chunk:
            return chunk
        self._count_bytes(len(chunk))
        self._window_bytes += len(chunk)
        self._check_speed()
        if not self._timer.expired():
            loop = asyncio.get_running_loop()
            self._timer.reschedule(loop.time() + self._limits.stall_seconds)
        return chunk

    def _check_speed(self) -> None:
        """A few bytes now and then would keep the time limit away for ever."""
        seconds = time.monotonic() - self._window_start
        if seconds < self._limits.slow_seconds:
            return
        if self._window_bytes < seconds * self._limits.slow_bytes_per_second:
            raise TimeoutError
        self._window_start = time.monotonic()
        self._window_bytes = 0


@asynccontextmanager
async def open_reply(
    session: aiohttp.ClientSession, url: str, headers: Mapping[str, str]
) -> AsyncIterator[aiohttp.ClientResponse]:
    response = await session.get(
        url, headers={"Accept-Encoding": "identity", **headers}, allow_redirects=False
    )
    try:
        yield response
    finally:
        # Drops the connection if the body was not read to its end, and otherwise
        # leaves it open for the next piece.
        response.close()


async def fetch_piece(
    session: aiohttp.ClientSession,
    url: str,
    attempt: Attempt,
    expected: FileVersion,
    limits: Limits,
    *,
    count_bytes: Callable[[int], None],
    on_valid_reply: Callable[[], None],
) -> bytearray:
    """Return the whole piece, checked, or raise."""
    piece = attempt.piece
    headers = {"Range": f"bytes={piece.start}-{piece.last}"}
    if expected.etag:
        # The server then sends a part only if the file is still the same.
        headers["If-Range"] = expected.etag
    data = bytearray()

    def count(size: int) -> None:
        attempt.received += size
        count_bytes(size)

    try:
        with explained_errors():
            async with asyncio.timeout(limits.stall_seconds) as timer:
                # Set before connecting, so that stop() works from the start.
                attempt.timer = timer
                async with open_reply(session, url, headers) as response:
                    check_piece_reply(response, piece, expected)
                    on_valid_reply()
                    reader = BodyReader(response, timer, limits, count)
                    while chunk := await reader.read():
                        if attempt.superseded:
                            raise SupersededError
                        data += chunk
                        if len(data) > piece.size:
                            break
    except RequestFailedError:
        if attempt.superseded:
            raise SupersededError from None
        raise
    finally:
        # The time limit has ended, so stop() must not touch it any more.
        attempt.timer = None
    if len(data) != piece.size:
        raise RequestFailedError(
            FailureKind.BAD_REPLY, "The server sent a wrong number of bytes"
        )
    return data
