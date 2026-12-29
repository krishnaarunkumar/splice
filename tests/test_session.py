"""Sessions tied to one interface. Loopback stands in for a real network."""

import asyncio
import socket
import ssl
from collections.abc import AsyncIterator
from pathlib import Path

import aiohttp
import pytest
from aiohttp import web
from fakes import LOOPBACK, FakeNetworks, fake_platform
from file_server import create_app

from downloader.netif.binding_linux import LinuxSocketBinder, parse_kernel_version
from downloader.netif.commands_linux import run_command
from downloader.netif.models import InternetStatus, Reachability
from downloader.netif.reachability import (
    check_internet,
    classify_status,
    request_check,
)
from downloader.netif.resolver import InterfaceResolver
from downloader.netif.session import DOWNLOAD_TIMEOUT, open_session
from downloader.netif.source import UnsupportedKernelError

CONTENT = bytes(range(256)) * 40


def address(runner: web.AppRunner) -> str:
    port: int = runner.addresses[0][1]
    return f"127.0.0.1:{port}"


@pytest.fixture
async def server(tmp_path: Path) -> AsyncIterator[str]:
    (tmp_path / "file.bin").write_bytes(CONTENT)
    runner = web.AppRunner(create_app(tmp_path), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    yield f"http://{address(runner)}"
    await runner.cleanup()


async def test_range_request(server: str) -> None:
    async with (
        open_session("lo", [], LinuxSocketBinder()) as session,
        session.get(
            f"{server}/files/file.bin", headers={"Range": "bytes=100-299"}
        ) as response,
    ):
        assert response.status == 206
        assert response.headers["Content-Range"] == f"bytes 100-299/{len(CONTENT)}"
        assert await response.read() == CONTENT[100:300]


async def test_range_outside_the_file(server: str) -> None:
    async with (
        open_session("lo", [], LinuxSocketBinder()) as session,
        session.get(
            f"{server}/files/file.bin", headers={"Range": "bytes=999999-"}
        ) as response,
    ):
        assert response.status == 416


async def test_environment_proxy_is_ignored(
    server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Port 1 refuses connections, so using this proxy would fail.
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
    async with (
        open_session("lo", [], LinuxSocketBinder()) as session,
        session.get(f"{server}/files/file.bin") as response,
    ):
        assert response.status == 200


def refuse_one_handshake(listener: socket.socket, tls: ssl.SSLContext) -> None:
    """Serve TLS once. The client is expected to end the handshake."""
    connection, _ = listener.accept()
    with connection, pytest.raises((ssl.SSLError, ConnectionError)):
        tls.wrap_socket(connection, server_side=True).recv(1)


async def test_untrusted_certificate_is_refused(tmp_path: Path) -> None:
    key, certificate = tmp_path / "key.pem", tmp_path / "cert.pem"
    command = "openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=127.0.0.1"
    await run_command(*command.split(), "-keyout", str(key), "-out", str(certificate))
    tls = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    tls.load_cert_chain(certificate, key)
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(5)
        port = listener.getsockname()[1]
        async with (
            asyncio.TaskGroup() as group,
            open_session("lo", [], LinuxSocketBinder()) as session,
        ):
            group.create_task(asyncio.to_thread(refuse_one_handshake, listener, tls))
            with pytest.raises(aiohttp.ClientConnectorCertificateError):
                await session.get(f"https://127.0.0.1:{port}/")


def test_downloads_have_no_total_timeout() -> None:
    assert DOWNLOAD_TIMEOUT.total is None
    assert DOWNLOAD_TIMEOUT.sock_connect
    assert DOWNLOAD_TIMEOUT.sock_read


def test_socket_is_bound_and_non_blocking() -> None:
    factory = LinuxSocketBinder().socket_factory("lo")
    with factory(
        (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("127.0.0.1", 80))
    ) as bound:
        option = bound.getsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, 16)
        assert option.rstrip(b"\0") == b"lo"
        assert not bound.getblocking()


def test_factory_closes_the_socket_when_binding_fails() -> None:
    # An unclosed socket would fail this test through the leak guard.
    factory = LinuxSocketBinder().socket_factory("nosuchnetwork")
    with pytest.raises(OSError, match="No such device"):
        factory((socket.AF_INET, socket.SOCK_STREAM, 0, "", ("127.0.0.1", 80)))


def test_factory_refuses_ipv6() -> None:
    factory = LinuxSocketBinder().socket_factory("lo")
    with pytest.raises(OSError, match="IPv4"):
        factory((socket.AF_INET6, socket.SOCK_STREAM, 0, "", ("::1", 80)))


@pytest.mark.parametrize("release", ["5.6.19-generic", "4.19.0"])
def test_old_kernel_gets_a_clear_message(release: str) -> None:
    with pytest.raises(UnsupportedKernelError, match=r"5\.7 or newer.*" + release):
        LinuxSocketBinder(release).check_support()


@pytest.mark.parametrize("release", ["5.7.0", "5.15.0-91-generic", "7.3.9-1-cachyos"])
def test_new_kernel_is_supported(release: str) -> None:
    LinuxSocketBinder(release).check_support()


def test_unreadable_kernel_version() -> None:
    with pytest.raises(UnsupportedKernelError, match="Cannot read"):
        parse_kernel_version("unknown")


async def test_missing_dns_servers_are_reported() -> None:
    async with open_session("lo", [], LinuxSocketBinder()) as session:
        status = await request_check(session, "http://example.invalid/")
    assert status.reachability is Reachability.OFFLINE
    assert status.reason is not None
    assert "no DNS server is known" in status.reason


async def test_resolver_uses_only_the_given_servers() -> None:
    resolver = InterfaceResolver("lo", ["192.0.2.1"])
    try:
        assert resolver._resolver is not None
        assert list(resolver._resolver.nameservers) == ["192.0.2.1"]
    finally:
        await resolver.close()


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (204, Reachability.ONLINE),
        (200, Reachability.LOGIN_PAGE),
        (302, Reachability.LOGIN_PAGE),
        (511, Reachability.LOGIN_PAGE),
        (404, Reachability.OFFLINE),
        (503, Reachability.OFFLINE),
    ],
)
def test_check_answers(status: int, expected: Reachability) -> None:
    assert classify_status(status).reachability is expected


async def test_failure_reason_hides_the_url_and_adds_the_diagnosis() -> None:
    platform = fake_platform(FakeNetworks(), "Filtering is strict.")
    status = await check_internet(platform, LOOPBACK, "http://127.0.0.1:1/?token=abc")
    assert status == InternetStatus(
        Reachability.OFFLINE,
        "connection failed (ClientConnectorError). Filtering is strict.",
    )
