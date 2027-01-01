"""`check <url>` against local servers. Fake networks stand in for real ones."""

import asyncio

import pytest
from aiohttp import web
from link_fakes import Handler, networks, part, serve, source_address

from downloader.probe.checker import check_link
from downloader.probe.models import (
    CheckLimits,
    LinkReport,
    LinkResult,
    Outcome,
    SingleReason,
)
from downloader.probe.request import MAX_REDIRECTS

FIRST = source_address(0)


def quick(seconds: float) -> CheckLimits:
    return CheckLimits(total_seconds=seconds, first_wait=0.01)


async def check(
    handler: Handler, path: str = "/file.bin", count: int = 2, seconds: float = 5
) -> LinkReport:
    async with serve(handler) as base:
        return await check_link(networks(count), base + path, limits=quick(seconds))


def outcomes(report: LinkReport) -> list[Outcome]:
    return [item.reply.outcome for item in report.checks]


async def test_range_support() -> None:
    seen: list[tuple[str, str | None, str | None]] = []

    async def handler(request: web.Request) -> web.Response:
        seen.append(
            (
                request.method,
                request.headers.get("Range"),
                request.headers.get("Accept-Encoding"),
            )
        )
        return part(
            **{
                "Content-Type": "application/zip",
                "Last-Modified": "Mon, 28 Dec 2026 10:00:00 GMT",
                "Content-Disposition": 'attachment; filename="../data.zip"',
            }
        )

    report = await check(handler, count=3)
    assert report.result is LinkResult.READY_MULTI
    assert report.reason is None
    assert report.warning is None
    assert seen == [("GET", "bytes=0-0", "identity")] * 3
    file = report.checks[0].reply.file
    assert file is not None
    assert (file.name, file.size, file.etag) == ("data.zip", 1000, '"v1"')
    assert file.content_type == "application/zip"
    assert file.last_modified == "Mon, 28 Dec 2026 10:00:00 GMT"


@pytest.mark.parametrize("etag", [None, 'W/"v1"'])
async def test_without_a_strong_etag_there_is_a_warning(etag: str | None) -> None:
    async def handler(request: web.Request) -> web.Response:
        return part(etag=etag)

    report = await check(handler)
    assert report.result is LinkResult.READY_MULTI
    assert report.warning is not None


async def test_full_reply_is_not_downloaded() -> None:
    chunk = bytes(65536)
    total = 4000 * len(chunk)
    sent = 0
    finished = asyncio.Event()

    async def handler(request: web.Request) -> web.StreamResponse:
        nonlocal sent
        response = web.StreamResponse(headers={"Content-Length": str(total)})
        await response.prepare(request)
        try:
            while sent < total:
                await response.write(chunk)
                sent += len(chunk)
        except ConnectionError:
            pass
        finally:
            finished.set()
        return response

    async with serve(handler) as base:
        report = await check_link(networks(1), f"{base}/big.bin")
        async with asyncio.timeout(5):
            await finished.wait()
    assert report.result is LinkResult.SINGLE_NETWORK
    assert report.reason is SingleReason.NO_RANGES
    file = report.checks[0].reply.file
    assert file is not None
    assert file.size == total
    # Only what fits in the socket buffers was sent.
    assert sent < total / 4


async def test_redirect_keeps_both_addresses() -> None:
    async def handler(request: web.Request) -> web.Response:
        if request.path == "/start":
            raise web.HTTPFound("/files/real.bin?token=secret")
        return part()

    report = await check(handler, "/start")
    assert report.result is LinkResult.READY_MULTI
    assert report.url is not None
    assert report.url.endswith("/start")
    final = report.checks[0].reply.final_url
    assert final is not None
    assert final.endswith("/files/real.bin?token=secret")
    file = report.checks[0].reply.file
    assert file is not None
    assert file.name == "real.bin"


@pytest.mark.parametrize(
    ("hops", "expected"),
    [
        (MAX_REDIRECTS, Outcome.RANGES),
        (MAX_REDIRECTS + 1, Outcome.TOO_MANY_REDIRECTS),
    ],
)
async def test_redirect_limit(hops: int, expected: Outcome) -> None:
    async def handler(request: web.Request) -> web.Response:
        step = int(request.path.strip("/"))
        if step < hops:
            raise web.HTTPTemporaryRedirect(f"/{step + 1}")
        return part()

    report = await check(handler, "/0", count=1)
    assert outcomes(report) == [expected]


@pytest.mark.parametrize("target", ["ftp://example.invalid/a", "http://u:p@host/a"])
async def test_redirect_to_an_unusable_address(target: str) -> None:
    async def handler(request: web.Request) -> web.Response:
        return web.Response(status=302, headers={"Location": target})

    report = await check(handler)
    assert outcomes(report) == [Outcome.BAD_REDIRECT] * 2
    assert report.result is LinkResult.UNREACHABLE
    assert "could not" not in report.explanation


async def test_spaces_in_a_path_are_accepted() -> None:
    async def handler(request: web.Request) -> web.Response:
        if request.path == "/my file":
            return web.Response(status=302, headers={"Location": "/real file.bin"})
        return part()

    report = await check(handler, "/my file")
    assert report.result is LinkResult.READY_MULTI


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/download", LinkResult.WEB_PAGE),
        ("/page.HTML", LinkResult.SINGLE_NETWORK),
    ],
)
async def test_html_reply(path: str, expected: LinkResult) -> None:
    async def handler(request: web.Request) -> web.Response:
        return web.Response(text="<html></html>", content_type="text/html")

    assert (await check(handler, path)).result is expected


@pytest.mark.parametrize(
    ("status", "result", "outcome"),
    [
        (401, LinkResult.ACCESS_DENIED, Outcome.ACCESS_DENIED),
        (403, LinkResult.ACCESS_DENIED, Outcome.ACCESS_DENIED),
        (404, LinkResult.LINK_EXPIRED_OR_MISSING, Outcome.NOT_FOUND),
        (410, LinkResult.LINK_EXPIRED_OR_MISSING, Outcome.NOT_FOUND),
        (416, LinkResult.UNREACHABLE, Outcome.RANGE_REFUSED),
        (418, LinkResult.UNREACHABLE, Outcome.OTHER_STATUS),
        (429, LinkResult.UNREACHABLE, Outcome.TOO_MANY_REQUESTS),
        (500, LinkResult.UNREACHABLE, Outcome.SERVER_ERROR),
        (502, LinkResult.UNREACHABLE, Outcome.SERVER_ERROR),
        (503, LinkResult.UNREACHABLE, Outcome.SERVER_BUSY),
    ],
)
async def test_error_status(status: int, result: LinkResult, outcome: Outcome) -> None:
    async def handler(request: web.Request) -> web.Response:
        return web.Response(status=status)

    report = await check(handler)
    assert report.result is result
    assert outcomes(report) == [outcome] * 2
    assert [item.reply.status for item in report.checks] == [status] * 2
    assert report.explanation.startswith("The server answered")
    assert "reach" not in report.explanation


@pytest.mark.parametrize("value", ["120", "Tue, 29 Dec 2026 12:00:00 GMT"])
async def test_retry_after_is_kept(value: str) -> None:
    async def handler(request: web.Request) -> web.Response:
        return web.Response(status=503, headers={"Retry-After": value})

    report = await check(handler)
    assert report.checks[0].reply.retry_after == value
    assert "The server is busy, try again later." in report.explanation
    assert report.next_step == "Wait a while and check again."


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Content-Range": "bytes 0-1/1000"},
        {"Content-Range": "bytes 0-0/0"},
        {"Content-Range": "items 0-0/1000"},
        {"Content-Range": "bytes 0-0/1000", "Content-Encoding": "gzip"},
    ],
)
async def test_wrong_content_range(headers: dict[str, str]) -> None:
    async def handler(request: web.Request) -> web.Response:
        return web.Response(status=206, body=b"x", headers=headers)

    report = await check(handler)
    assert outcomes(report) == [Outcome.WRONG_CONTENT_RANGE] * 2
    assert report.reason is SingleReason.WRONG_CONTENT_RANGE


async def test_unknown_size() -> None:
    async def handler(request: web.Request) -> web.Response:
        return part(size="*")

    report = await check(handler)
    assert outcomes(report) == [Outcome.RANGES] * 2
    assert report.reason is SingleReason.UNKNOWN_SIZE


@pytest.mark.parametrize(("size", "etag"), [(1000, '"v2"'), (2000, '"v1"')])
async def test_different_files(size: int, etag: str) -> None:
    async def handler(request: web.Request) -> web.Response:
        return part() if request.remote == FIRST else part(size, etag)

    report = await check(handler, count=3)
    assert report.result is LinkResult.SINGLE_NETWORK
    assert report.reason is SingleReason.FILE_DIFFERS


async def test_one_network_connected() -> None:
    async def handler(request: web.Request) -> web.Response:
        return part()

    report = await check(handler, count=1)
    assert report.reason is SingleReason.ONE_NETWORK_CONNECTED


async def test_link_works_on_only_one_network() -> None:
    async def handler(request: web.Request) -> web.Response:
        return part() if request.remote == FIRST else web.Response(status=403)

    report = await check(handler)
    assert report.result is LinkResult.SINGLE_NETWORK
    assert report.reason is SingleReason.ONE_NETWORK_WORKED
    assert outcomes(report) == [Outcome.RANGES, Outcome.ACCESS_DENIED]


async def test_one_bad_network_does_not_spoil_two_good_ones() -> None:
    async def handler(request: web.Request) -> web.Response:
        if request.remote == source_address(2):
            return web.Response(status=500)
        return part()

    report = await check(handler, count=3)
    assert report.result is LinkResult.READY_MULTI
    assert report.explanation.startswith("2 of 3")


@pytest.mark.parametrize("working", [0, 1])
async def test_hanging_server(working: int) -> None:
    release = asyncio.Event()

    async def handler(request: web.Request) -> web.Response:
        if working and request.remote == FIRST:
            return part()
        await release.wait()
        return part()

    async with serve(handler) as base:
        report = await check_link(networks(2), f"{base}/f", limits=quick(0.3))
        release.set()
    assert outcomes(report)[1] is Outcome.TIMED_OUT
    if working:
        assert report.reason is SingleReason.ONE_NETWORK_WORKED
    else:
        assert report.result is LinkResult.UNREACHABLE
        assert report.explanation.startswith("The server was reached, but is too slow")


async def test_refused_connection() -> None:
    report = await check_link(networks(2), "http://127.0.0.1:1/f", limits=quick(5))
    assert outcomes(report) == [Outcome.CONNECTION_FAILED] * 2
    assert report.result is LinkResult.UNREACHABLE


async def test_no_networks() -> None:
    report = await check_link(networks(0), "http://127.0.0.1:1/f")
    assert report.result is LinkResult.UNREACHABLE
    assert report.explanation == "No network is connected."


@pytest.mark.parametrize(
    "url",
    [
        "",
        "example.com/file",
        "ftp://example.com/file",
        "http://",
        "http://user:password@example.com/",
        "http://example.com:99999/",
        "http://exa mple.com/",
        "http://[::1/",
    ],
)
async def test_invalid_url(url: str) -> None:
    report = await check_link(networks(2), url)
    assert report.result is LinkResult.INVALID_URL
    assert report.url is None
    assert report.checks == ()
