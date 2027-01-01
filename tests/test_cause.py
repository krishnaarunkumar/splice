"""Telling a dead network, a DNS problem and a slow server apart.

Real sockets on loopback stand in for the servers, also for those that stay silent.
"""

import asyncio
import socket
from collections.abc import AsyncIterator, Iterator, Sequence
from dataclasses import replace

import pytest
from aiohttp import web
from dns_server import DnsServer
from fakes import LOOPBACK, FakeNetworks, fake_platform
from link_fakes import part, serve

from downloader.netif.models import NetworkInterface
from downloader.netif.source import Platform, SocketAddress
from downloader.probe.checker import check_link
from downloader.probe.command import format_report
from downloader.probe.models import CheckLimits, LinkReport, Outcome

QUICK = CheckLimits(total_seconds=3, connect_seconds=0.3, tries=2, first_wait=0.01)
NAME = "files.lab.test"


class FixedDns:
    def __init__(self, *servers: SocketAddress) -> None:
        self._servers = [f"{host}:{port}" for host, port in servers]

    async def servers_for(self, interface: NetworkInterface) -> Sequence[str]:
        return self._servers


@pytest.fixture
def silent_dns() -> Iterator[SocketAddress]:
    """Receives questions and never answers."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as server:
        server.bind(("127.0.0.1", 0))
        yield server.getsockname()


@pytest.fixture
async def working_dns() -> AsyncIterator[SocketAddress]:
    transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
        lambda: DnsServer(NAME, "127.0.0.1"), local_addr=("127.0.0.1", 0)
    )
    yield transport.get_extra_info("sockname")
    transport.close()
    await asyncio.sleep(0)


@pytest.fixture
def silent_server() -> Iterator[SocketAddress]:
    """Its queue is full, so Linux ignores every new connection."""
    with socket.socket() as server, socket.socket() as first:
        server.bind(("127.0.0.1", 0))
        server.listen(0)
        first.connect(server.getsockname())
        yield server.getsockname()


@pytest.fixture
def landmark() -> Iterator[SocketAddress]:
    with socket.create_server(("127.0.0.1", 0)) as server:
        yield server.getsockname()


@pytest.fixture
def no_landmark() -> Iterator[SocketAddress]:
    """Bound but not listening, so it accepts nothing."""
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        yield server.getsockname()


def platform(
    *dns: SocketAddress, landmark: SocketAddress, explanation: str | None = None
) -> Platform:
    return replace(
        fake_platform(FakeNetworks(LOOPBACK), explanation),
        dns_source=FixedDns(*dns),
        landmarks=[landmark],
    )


def outcome(report: LinkReport) -> Outcome:
    (check,) = report.checks
    return check.reply.outcome


@pytest.mark.parametrize("servers", [1, 2])
async def test_silent_dns_on_a_working_network(
    silent_dns: SocketAddress, landmark: SocketAddress, servers: int
) -> None:
    # aiodns needs longer for two servers than one connection may take.
    used = platform(*[silent_dns] * servers, landmark=landmark)
    report = await check_link(used, f"http://{NAME}/f", limits=QUICK)
    assert outcome(report) is Outcome.DNS_FAILED
    text = format_report(report)
    assert "The internet works on this network, but the DNS lookup failed" in text
    assert "another DNS server" in report.next_step


async def test_dead_network_is_not_called_a_dns_problem(
    silent_dns: SocketAddress, no_landmark: SocketAddress
) -> None:
    used = platform(silent_dns, landmark=no_landmark, explanation="It has no route")
    report = await check_link(used, f"http://{NAME}/f", limits=QUICK)
    assert outcome(report) is Outcome.NO_INTERNET
    message = report.checks[0].reply.message
    assert message.startswith("Nothing on the internet answers over this network")
    assert message.endswith("It has no route")
    assert "No connected network reaches the internet" in report.explanation


async def test_unknown_name_is_a_problem_of_the_link(
    working_dns: SocketAddress, no_landmark: SocketAddress
) -> None:
    # A DNS server answered, so the landmarks are not even asked.
    used = platform(working_dns, landmark=no_landmark)
    report = await check_link(used, "http://typo.lab.test/f", limits=QUICK)
    assert outcome(report) is Outcome.NAME_NOT_FOUND
    assert "typing mistakes" in report.next_step


@pytest.mark.parametrize("works", [True, False])
async def test_server_that_accepts_no_connection(
    working_dns: SocketAddress,
    silent_server: SocketAddress,
    landmark: SocketAddress,
    no_landmark: SocketAddress,
    works: bool,
) -> None:
    used = platform(working_dns, landmark=landmark if works else no_landmark)
    url = f"http://{NAME}:{silent_server[1]}/f"
    report = await check_link(used, url, limits=QUICK)
    expected = Outcome.NOT_CONNECTED if works else Outcome.NO_INTERNET
    assert outcome(report) is expected


async def test_slow_server(
    working_dns: SocketAddress, no_landmark: SocketAddress
) -> None:
    async def handler(_: web.Request) -> web.Response:
        await asyncio.sleep(60)
        return part()

    used = platform(working_dns, landmark=no_landmark)
    async with serve(handler) as base:
        url = base.replace("127.0.0.1", NAME)
        report = await check_link(used, url, limits=replace(QUICK, total_seconds=0.5))
    assert outcome(report) is Outcome.TIMED_OUT
    assert "too slow to answer" in report.checks[0].reply.message


async def test_slow_server_after_a_redirect(
    silent_server: SocketAddress, landmark: SocketAddress
) -> None:
    async def handler(_: web.Request) -> web.Response:
        target = f"http://127.0.0.1:{silent_server[1]}/f"
        return web.Response(status=302, headers={"Location": target})

    async with serve(handler) as base:
        report = await check_link(platform(landmark=landmark), base, limits=QUICK)
    assert outcome(report) is Outcome.NOT_CONNECTED
    message = report.checks[0].reply.message
    assert message.startswith("The server redirected, but then: the internet works")


async def test_later_try_that_gets_further_decides(
    monkeypatch: pytest.MonkeyPatch,
    silent_dns: SocketAddress,
    working_dns: SocketAddress,
    landmark: SocketAddress,
) -> None:
    """DNS works again at the second try, but then the server is slow."""
    dns = [silent_dns, working_dns]

    async def servers_for(_: FixedDns, __: NetworkInterface) -> Sequence[str]:
        host, port = dns.pop(0)
        return [f"{host}:{port}"]

    async def handler(_: web.Request) -> web.Response:
        await asyncio.sleep(60)
        return part()

    monkeypatch.setattr(FixedDns, "servers_for", servers_for)
    async with serve(handler) as base:
        url = base.replace("127.0.0.1", NAME)
        limits = replace(QUICK, total_seconds=1)
        report = await check_link(platform(landmark=landmark), url, limits=limits)
    assert not dns
    assert outcome(report) is Outcome.TIMED_OUT
