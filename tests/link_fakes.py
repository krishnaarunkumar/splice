"""Fake networks for link checks, and a server that can tell them apart.

Each network connects from its own loopback address, so a handler can treat one
network differently by looking at `request.remote`.
"""

import socket
import ssl
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from aiohttp import AddrInfoType, SocketFactoryType, web
from fakes import FakeNetworks, FixedDiagnoser, NoDnsServers

from downloader.netif.models import NetworkInterface, NetworkType
from downloader.netif.source import Platform

Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]


def source_address(index: int) -> str:
    return f"127.0.0.{index + 2}"


class SourceAddressBinder:
    def __init__(self, addresses: dict[str, str]) -> None:
        self._addresses = addresses

    def check_support(self) -> None:
        pass

    def socket_factory(self, interface_name: str) -> SocketFactoryType:
        def create_socket(address: AddrInfoType) -> socket.socket:
            bound = socket.socket(*address[:3])
            bound.setblocking(False)
            bound.bind((self._addresses[interface_name], 0))
            return bound

        return create_socket


def networks(count: int) -> Platform:
    """Networks named net0, net1 and so on."""
    interfaces = [
        NetworkInterface(f"net{i}", source_address(i), None, NetworkType.ETHERNET)
        for i in range(count)
    ]
    return Platform(
        network_source=FakeNetworks(*interfaces),
        dns_source=NoDnsServers(),
        binder=SourceAddressBinder({item.name: item.ip for item in interfaces}),
        diagnoser=FixedDiagnoser(),
    )


@asynccontextmanager
async def serve(
    handler: Handler, tls: ssl.SSLContext | None = None
) -> AsyncIterator[str]:
    """Answer every path with one handler. Gives the server's base address."""
    app = web.Application()
    app.router.add_route("*", "/{path:.*}", handler)
    # Cancelling handlers whose client left keeps slow ones from outliving a test.
    runner = web.AppRunner(
        app, access_log=None, shutdown_timeout=0.1, handler_cancellation=True
    )
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 0, ssl_context=tls).start()
        scheme = "https" if tls else "http"
        yield f"{scheme}://127.0.0.1:{runner.addresses[0][1]}"
    finally:
        await runner.cleanup()


def part(
    size: int | str = 1000, etag: str | None = '"v1"', **headers: str
) -> web.Response:
    """A correct reply to a request for the first byte."""
    values = {"Content-Range": f"bytes 0-0/{size}", **headers}
    if etag:
        values["ETag"] = etag
    return web.Response(status=206, body=b"x", headers=values)
