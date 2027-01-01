"""One HTTP session per interface."""

import socket
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager

import aiohttp

from downloader.netif.cookies import EncryptedCookieJar
from downloader.netif.resolver import InterfaceResolver
from downloader.netif.source import SocketBinder
from downloader.netif.stage import stage_tracing

# No total limit, because a large download may take hours. DNS lookups are
# limited by the resolver instead.
DOWNLOAD_TIMEOUT = aiohttp.ClientTimeout(total=None, sock_connect=10, sock_read=30)


@asynccontextmanager
async def open_session(
    interface_name: str,
    dns_servers: Sequence[str],
    binder: SocketBinder,
    *,
    connect_seconds: float | None = None,
) -> AsyncGenerator[aiohttp.ClientSession]:
    """Open a session whose lookups and connections all use one interface.

    `connect_seconds` limits DNS, TCP and TLS together, for each connection.
    """
    binder.check_support()
    resolver = InterfaceResolver(interface_name, dns_servers)
    try:
        connector = aiohttp.TCPConnector(
            resolver=resolver,
            family=socket.AF_INET,
            socket_factory=binder.socket_factory(interface_name),
        )
        async with aiohttp.ClientSession(
            connector=connector,
            cookie_jar=EncryptedCookieJar(),
            timeout=aiohttp.ClientTimeout(
                total=None,
                connect=connect_seconds,
                sock_connect=DOWNLOAD_TIMEOUT.sock_connect,
                sock_read=DOWNLOAD_TIMEOUT.sock_read,
            ),
            trace_configs=[stage_tracing()],
            trust_env=False,
        ) as session:
            yield session
    finally:
        # aiohttp leaves a resolver that it did not create open.
        await resolver.close()
