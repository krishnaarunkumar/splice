"""One HTTP session per interface."""

import socket
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager

import aiohttp

from downloader.netif.resolver import InterfaceResolver
from downloader.netif.source import SocketBinder

# No total limit, because a large download may take hours. DNS lookups are
# limited by the resolver instead.
DOWNLOAD_TIMEOUT = aiohttp.ClientTimeout(total=None, sock_connect=10, sock_read=30)


@asynccontextmanager
async def open_session(
    interface_name: str, dns_servers: Sequence[str], binder: SocketBinder
) -> AsyncGenerator[aiohttp.ClientSession]:
    """Open a session whose lookups and connections all use one interface."""
    binder.check_support()
    resolver = InterfaceResolver(interface_name, dns_servers)
    try:
        connector = aiohttp.TCPConnector(
            resolver=resolver,
            family=socket.AF_INET,
            socket_factory=binder.socket_factory(interface_name),
        )
        async with aiohttp.ClientSession(
            connector=connector, timeout=DOWNLOAD_TIMEOUT, trust_env=False
        ) as session:
            yield session
    finally:
        # aiohttp leaves a resolver that it did not create open.
        await resolver.close()
