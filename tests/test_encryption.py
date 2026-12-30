"""Redirects from https to http, and what is sent to the http address."""

import asyncio
import hashlib
import ssl
import subprocess
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.abc import ResolveResult
from engine_fakes import FileServer, check_saved, downloading, is_check, random_file
from link_fakes import networks, serve

from downloader.engine.command import run_get
from downloader.engine.local_linux import linux_system
from downloader.engine.models import Checksum, DownloadRequest
from downloader.netif.resolver import InterfaceResolver
from downloader.probe.checker import check_link
from downloader.probe.command import run_check
from downloader.probe.models import Outcome

HOST = "files.test"
# Everything that Splice may tell a server. None of it is private.
HARMLESS = {"Host", "Accept", "Accept-Encoding", "User-Agent", "Range", "If-Range"}
WARNING = "This https link redirects to http"

Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]
Start = Callable[[Handler, bool], Awaitable[str]]


@pytest.fixture(scope="session")
def certificate(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    folder = tmp_path_factory.mktemp("tls")
    key, certificate = folder / "key.pem", folder / "cert.pem"
    command = "openssl req -x509 -newkey rsa:2048 -nodes -days 1"
    subprocess.run(
        [*command.split(), "-subj", f"/CN={HOST}", "-addext",
         f"subjectAltName=DNS:{HOST}", "-keyout", key, "-out", certificate],
        check=True, capture_output=True,
    )  # fmt: skip
    return key, certificate


@pytest.fixture
async def start(
    certificate: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Start]:
    """Start servers that share one host name, as a real site would. Cookies are
    never kept for bare IP addresses, so those would prove nothing."""

    async def resolve(
        _: InterfaceResolver, host: str, port: int = 0, family: int = 0
    ) -> list[ResolveResult]:
        assert host == HOST
        return [
            ResolveResult(
                hostname=host, host="127.0.0.1", port=port, family=2, proto=0, flags=0
            )
        ]

    key, public = certificate
    trusting = ssl.create_default_context(cafile=public)
    monkeypatch.setattr("aiohttp.connector._SSL_CONTEXT_VERIFIED", trusting)
    monkeypatch.setattr(InterfaceResolver, "resolve", resolve)
    server_side = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    server_side.load_cert_chain(public, key)
    async with AsyncExitStack() as stack:

        async def begin(handler: Handler, encrypted: bool) -> str:
            tls = server_side if encrypted else None
            base = await stack.enter_async_context(serve(handler, tls))
            return base.replace("127.0.0.1", HOST)

        yield begin


def watched(server: FileServer) -> tuple[Handler, list[dict[str, str]]]:
    seen: list[dict[str, str]] = []

    async def handler(request: web.Request) -> web.StreamResponse:
        seen.append(dict(request.headers))
        return await server.handle(request)

    return handler, seen


def redirect_to(target: str) -> Handler:
    async def handler(_: web.Request) -> web.Response:
        # Not marked as Secure, which is a common mistake.
        return web.Response(
            status=302,
            headers={"Location": target, "Set-Cookie": "session=secret; Path=/"},
        )

    return handler


async def test_nothing_private_reaches_the_http_address(
    start: Start, tmp_path: Path
) -> None:
    server = FileServer(random_file())
    handler, seen = watched(server)
    plain = await start(handler, False)
    link = await start(redirect_to(f"{plain}/file.bin"), True)
    async with downloading(server, tmp_path, url=f"{link}/start") as (download, told):
        check_saved(await download.run(), server)
    assert len(seen) > 5  # the checks and the pieces
    for headers in seen:
        assert set(headers) <= HARMLESS
        assert "secret" not in str(headers)
    assert sum(WARNING in text for text in told) == 1


async def test_cookies_still_work_between_https_addresses(start: Start) -> None:
    server = FileServer(random_file())
    handler, seen = watched(server)
    end = await start(handler, True)
    link = await start(redirect_to(f"{end}/file.bin"), True)
    report = await check_link(networks(1), f"{link}/start")
    assert seen[0]["Cookie"] == "session=secret"
    assert not report.downgraded


async def test_only_leaving_encryption_is_reported(start: Start) -> None:
    server = FileServer(random_file())
    plain = await start(server.handle, False)
    encrypted = await start(server.handle, True)
    up = await start(redirect_to(f"{encrypted}/f"), False)
    down = await start(redirect_to(f"{plain}/f"), True)
    # Whoever changes the http reply in the middle chooses the last address.
    through = await start(redirect_to(f"{up}/f"), True)
    expected = {plain: False, encrypted: False, up: False, down: True, through: True}
    for link, downgraded in expected.items():
        report = await check_link(networks(2), f"{link}/f")
        assert report.downgraded is downgraded, link


async def test_failed_try_over_http_is_still_reported(start: Start) -> None:
    async def broken(request: web.Request) -> web.Response:
        assert request.transport is not None
        request.transport.abort()
        return web.Response()

    server = FileServer(random_file())
    targets = [await start(broken, False), await start(server.handle, True)]

    async def handler(request: web.Request) -> web.StreamResponse:
        return await redirect_to(f"{targets.pop(0)}/f")(request)

    link = await start(handler, True)
    report = await check_link(networks(1), f"{link}/f")
    assert report.checks[0].reply.outcome is Outcome.RANGES
    assert report.downgraded


async def test_check_command_warns(
    start: Start, capsys: pytest.CaptureFixture[str]
) -> None:
    server = FileServer(random_file())
    plain = await start(server.handle, False)
    link = await start(redirect_to(f"{plain}/f?token=hidden"), True)
    assert await asyncio.to_thread(run_check, networks(2), f"{link}/f") == 0
    output = capsys.readouterr().out
    assert f"Warning: {WARNING}" in output
    assert "splice get --checksum" in output
    assert output.count("Not encrypted: https redirected to http") == 2
    assert "Nothing to fix" not in output
    assert "hidden" not in output


async def test_check_command_warns_even_if_the_file_is_missing(
    start: Start, capsys: pytest.CaptureFixture[str]
) -> None:
    async def missing(_: web.Request) -> web.Response:
        return web.Response(status=404)

    link = await start(redirect_to(f"{await start(missing, False)}/f"), True)
    assert await asyncio.to_thread(run_check, networks(1), f"{link}/f") == 1
    assert WARNING in capsys.readouterr().out


@pytest.mark.parametrize("known", [True, False])
async def test_get_command_warns_and_says_how_it_ended(
    start: Start, tmp_path: Path, known: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    server = FileServer(random_file())
    plain = await start(server.handle, False)
    link = await start(redirect_to(f"{plain}/f.bin"), True)
    digest = hashlib.sha256(server.data).hexdigest()
    checksum = Checksum("sha256", digest) if known else None
    (tmp_path / "files").mkdir()
    request = DownloadRequest(f"{link}/f", tmp_path / "files", checksum=checksum)
    local = linux_system(tmp_path / "state")
    assert await asyncio.to_thread(run_get, networks(2), local, request) == 0
    output = capsys.readouterr().out
    assert output.count(WARNING) == 1
    if known:
        assert "Your checksum will show" in output
        assert "Verified: the sha256 checksum is right." in output
    else:
        assert "splice get --checksum" in output
        assert "Complete, checksum not provided. Warning: the file came" in output


@pytest.mark.parametrize("ranges", [True, False])
async def test_redirect_that_changes_during_the_download(
    start: Start, tmp_path: Path, ranges: bool
) -> None:
    """The first address expires, and only the new one leads to http."""
    server = FileServer(random_file())
    plain_requests: list[dict[str, str]] = []

    async def whole(request: web.Request) -> web.StreamResponse:
        if ranges:
            return await server.handle(request)
        response = web.StreamResponse(headers=server.headers())
        response.content_length = len(server.data)
        await response.prepare(request)
        if "Range" not in request.headers:
            await response.write(server.data)
        return response

    async def plain_handler(request: web.Request) -> web.StreamResponse:
        plain_requests.append(dict(request.headers))
        return await whole(request)

    async def first(request: web.Request) -> web.StreamResponse:
        if is_check(request):
            return await whole(request)
        return web.Response(status=403, headers={"Set-Cookie": "session=secret"})

    targets = [
        f"{await start(first, True)}/a",
        f"{await start(plain_handler, False)}/a",
    ]
    asked = 0

    async def link_handler(request: web.Request) -> web.StreamResponse:
        nonlocal asked
        asked += 1
        return await redirect_to(targets[0 if asked == 1 else 1])(request)

    link = await start(link_handler, True)
    async with downloading(server, tmp_path, networks(1), url=f"{link}/file.bin") as (
        download,
        told,
    ):
        result = await download.run()
    check_saved(result, server)
    assert result.downgraded
    assert sum(WARNING in text for text in told) == 1
    assert plain_requests
    assert all(set(headers) <= HARMLESS for headers in plain_requests)
