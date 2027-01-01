"""Test a network without DNS and without the server of a link."""

import asyncio
import socket

from downloader.netif.models import NetworkInterface
from downloader.netif.source import Platform, SocketAddress, SocketBinder

# Public DNS services of two companies, so that one of them may be down or blocked.
# They also accept HTTPS connections. Splice only connects, and sends nothing.
PUBLIC_LANDMARKS: tuple[SocketAddress, ...] = (("1.1.1.1", 443), ("8.8.8.8", 443))
# Long enough for one lost packet to be sent again.
LANDMARK_SECONDS = 3.0


async def _accepts(binder: SocketBinder, name: str, address: SocketAddress) -> bool:
    loop = asyncio.get_running_loop()
    try:
        create_socket = binder.socket_factory(name)
        with create_socket(
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", address)
        ) as connection:
            async with asyncio.timeout(LANDMARK_SECONDS):
                await loop.sock_connect(connection, address)
    except OSError:
        # Also a timeout. A refusal does not count: these never refuse, so it
        # comes from a router on the way.
        return False
    return True


async def reaches_internet(
    platform: Platform, interface: NetworkInterface
) -> bool | None:
    """None if there is no landmark to ask, so nothing is known."""
    if not platform.landmarks:
        return None
    async with asyncio.TaskGroup() as group:
        tasks = [
            group.create_task(_accepts(platform.binder, interface.name, address))
            for address in platform.landmarks
        ]
    return any(task.result() for task in tasks)
