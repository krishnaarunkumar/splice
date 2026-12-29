"""One request for one piece, against a local server."""

import asyncio
import os
import time
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import aiohttp
import pytest
from aiohttp import web
from link_fakes import Handler, serve

from downloader.engine.fetch import SupersededError, fetch_piece
from downloader.engine.models import (
    FileVersion,
    Limits,
    Piece,
    RemoteFileChangedError,
)
from downloader.engine.pieces import Attempt
from downloader.engine.reply import FailureKind, RequestFailedError, parse_retry_after
from downloader.engine.stats import NetworkStats, SmoothedSpeed

DATA = os.urandom(1000)
PIECE = Piece(1, 100, 50)
BODY = DATA[100:150]
DATE = "Mon, 28 Dec 2026 10:00:00 GMT"
OTHER_DATE = "Tue, 29 Dec 2026 10:00:00 GMT"
STRONG = FileVersion(1000, '"v1"', DATE)
NO_ETAG = FileVersion(1000, None, DATE)
LIMITS = Limits(stall_seconds=0.3)


async def fetch(
    handler: Handler,
    expected: FileVersion = STRONG,
    limits: Limits = LIMITS,
    attempt: Attempt | None = None,
    stats: NetworkStats | None = None,
) -> bytes:
    attempt = attempt or Attempt(PIECE, "net0", time.monotonic())
    stats = stats or NetworkStats()
    async with serve(handler) as base, aiohttp.ClientSession() as session:
        data = await fetch_piece(
            session,
            f"{base}/f?token=secret",
            attempt,
            expected,
            limits,
            count_bytes=stats.add_bytes,
            on_valid_reply=lambda: None,
        )
    return bytes(data)


def reply(
    content_range: str | None = "bytes 100-149/1000",
    body: bytes = BODY,
    status: int = 206,
    **headers: str,
) -> Handler:
    values = {name.replace("_", "-"): value for name, value in headers.items()}
    if content_range:
        values["Content-Range"] = content_range

    async def handler(_: web.Request) -> web.Response:
        return web.Response(status=status, body=body, headers=values)

    return handler


async def failure(
    handler: Handler, expected: FileVersion = STRONG
) -> RequestFailedError:
    with pytest.raises(RequestFailedError) as caught:
        await fetch(handler, expected)
    assert "secret" not in str(caught.value)
    return caught.value


@pytest.mark.parametrize(("expected", "if_range"), [(STRONG, '"v1"'), (NO_ETAG, None)])
async def test_request_headers(expected: FileVersion, if_range: str | None) -> None:
    async def handler(request: web.Request) -> web.StreamResponse:
        assert request.headers["Range"] == "bytes=100-149"
        assert request.headers["Accept-Encoding"] == "identity"
        assert request.headers.get("If-Range") == if_range
        return await reply()(request)

    stats = NetworkStats()
    assert await fetch(handler, expected, stats=stats) == BODY
    assert stats.bytes_used == 50


@pytest.mark.parametrize(
    "handler",
    [
        reply(None),
        reply("bytes 100-148/1000"),
        reply("bytes 0-49/1000"),
        reply("bytes 100-149/*"),
        reply("bytes 100-149/1000, bytes 0-1/1000"),
        reply(body=BODY[:-1]),
        reply(body=BODY + b"x"),
        reply(Content_Encoding="gzip"),
        reply(status=500),
        reply(status=416),
    ],
)
async def test_wrong_replies_are_not_accepted(handler: Handler) -> None:
    assert (await failure(handler)).kind is FailureKind.BAD_REPLY


@pytest.mark.parametrize("extra", [b"", b"x" * 10])
async def test_wrong_length_without_an_announcement(extra: bytes) -> None:
    async def handler(request: web.Request) -> web.StreamResponse:
        response = web.StreamResponse(
            status=206, headers={"Content-Range": "bytes 100-149/1000"}
        )
        response.enable_chunked_encoding()
        await response.prepare(request)
        await response.write(BODY + extra if extra else BODY[:-1])
        return response

    assert (await failure(handler)).kind is FailureKind.BAD_REPLY


@pytest.mark.parametrize(
    ("expected", "handler"),
    [
        (STRONG, reply("bytes 100-149/1001")),
        (STRONG, reply(ETag='"v2"')),
        # Without a strong ETag the date decides, on 206 and on 200 alike.
        (NO_ETAG, reply(Last_Modified=OTHER_DATE)),
        (NO_ETAG, reply(Last_Modified=OTHER_DATE, ETag='W/"v1"')),
        (NO_ETAG, reply(None, DATA, 200, Last_Modified=OTHER_DATE)),
        (STRONG, reply(None, DATA, 200, ETag='"v2"')),
        (STRONG, reply(None, DATA + b"x", 200)),
        (STRONG, reply("bytes */90", b"", 416)),
    ],
)
async def test_changed_file_stops_the_download(
    expected: FileVersion, handler: Handler
) -> None:
    with pytest.raises(RemoteFileChangedError):
        await fetch(handler, expected)


async def test_date_does_not_matter_when_the_strong_etag_matches() -> None:
    assert await fetch(reply(ETag='"v1"', Last_Modified=OTHER_DATE)) == BODY


@pytest.mark.parametrize("expected", [STRONG, NO_ETAG])
async def test_unexpected_200_is_a_failed_piece_and_is_not_read(
    expected: FileVersion,
) -> None:
    size = 200_000_000
    sent = 0
    stopped = asyncio.Event()

    async def handler(request: web.Request) -> web.StreamResponse:
        nonlocal sent
        response = web.StreamResponse(
            headers={
                "Content-Length": str(size),
                "ETag": '"v1"',
                "Last-Modified": DATE,
            }
        )
        await response.prepare(request)
        try:
            while sent < size:
                await response.write(bytes(65536))
                sent += 65536
        except ConnectionError:
            pass
        finally:
            stopped.set()
        return response

    stats = NetworkStats()
    big = FileVersion(size, expected.etag, DATE)
    with pytest.raises(RequestFailedError) as caught:
        await fetch(handler, big, stats=stats)
    await stopped.wait()
    assert caught.value.kind is FailureKind.BAD_REPLY
    assert stats.bytes_used == 0
    # Only what fits in the socket buffers left the server.
    assert sent < size / 4


async def test_login_page_is_no_proof_of_a_change() -> None:
    page = reply(None, b"<html>", 200, Content_Type="text/html")
    assert (await failure(page)).kind is FailureKind.BAD_REPLY


@pytest.mark.parametrize("status", [429, 503])
async def test_busy_server(status: int) -> None:
    caught = await failure(reply(None, b"", status, Retry_After="7"))
    assert (caught.kind, caught.retry_after) == (FailureKind.BUSY, 7)


@pytest.mark.parametrize("status", [302, 401, 403, 404, 410])
async def test_expired_address(status: int) -> None:
    caught = await failure(reply(None, b"", status))
    assert caught.kind is FailureKind.ADDRESS_EXPIRED


def test_retry_after_forms() -> None:
    later = format_datetime(datetime.now(UTC) + timedelta(seconds=60), usegmt=True)
    seconds = parse_retry_after(later)
    assert seconds is not None
    assert 55 < seconds <= 60
    assert parse_retry_after("Mon, 01 Jan 2024 00:00:00 GMT") == 0
    assert parse_retry_after("soon") is None
    assert parse_retry_after(None) is None


def slowly(first: int, seconds: float) -> Handler:
    """Send some bytes, then one more at a time with a pause between them."""

    async def handler(request: web.Request) -> web.StreamResponse:
        response = web.StreamResponse(
            status=206,
            headers={"Content-Range": "bytes 100-149/1000", "Content-Length": "50"},
        )
        await response.prepare(request)
        await response.write(BODY[:first])
        for index in range(first, 50):
            await asyncio.sleep(seconds)
            await response.write(BODY[index : index + 1])
        return response

    return handler


async def test_stalled_connection_is_noticed_and_counted() -> None:
    stats = NetworkStats()
    with pytest.raises(RequestFailedError) as caught:
        await fetch(slowly(20, 5), stats=stats)
    assert caught.value.kind is FailureKind.DROPPED
    assert stats.bytes_used == 20


async def test_trickle_is_a_stall() -> None:
    limits = Limits(stall_seconds=5, slow_seconds=0.1, slow_bytes_per_second=10_000)
    with pytest.raises(RequestFailedError, match="stalled"):
        await fetch(slowly(0, 0.02), limits=limits)


async def test_dropped_connection() -> None:
    async def handler(request: web.Request) -> web.StreamResponse:
        response = web.StreamResponse(
            status=206,
            headers={"Content-Range": "bytes 100-149/1000", "Content-Length": "50"},
        )
        await response.prepare(request)
        await response.write(BODY[:20])
        assert request.transport is not None
        request.transport.abort()
        return response

    assert (await failure(handler)).kind is FailureKind.DROPPED


async def test_refused_connection() -> None:
    async with aiohttp.ClientSession() as session:
        with pytest.raises(RequestFailedError) as caught:
            await fetch_piece(
                session,
                "http://127.0.0.1:1/f",
                Attempt(PIECE, "net0", 0),
                STRONG,
                LIMITS,
                count_bytes=lambda _: None,
                on_valid_reply=lambda: None,
            )
    assert caught.value.kind is FailureKind.NO_CONNECTION


@pytest.mark.parametrize("first", [0, 20])
async def test_unwanted_request_stops_at_once(first: int) -> None:
    attempt = Attempt(PIECE, "net0", time.monotonic())
    started = time.monotonic()
    asyncio.get_running_loop().call_later(0.1, attempt.stop)
    with pytest.raises(SupersededError):
        await fetch(slowly(first, 5), limits=Limits(), attempt=attempt)
    assert time.monotonic() - started < 2


def test_smoothed_speed() -> None:
    now = 0.0
    speed = SmoothedSpeed(lambda: now)
    for _ in range(20):
        now += 1
        speed.add(1000)
    assert speed.read() == pytest.approx(1000)
    now += 1
    assert 500 < speed.read() < 1000
    now += 30
    assert speed.read() < 10
