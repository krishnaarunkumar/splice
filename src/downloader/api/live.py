"""The open live connections, so that a logout can close them."""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager, suppress

from aiohttp import web

from downloader.store.logins import LoginStore
from downloader.store.migrations import StoreError

# `splice logout` runs in another program, so look again and again.
_LOOK_SECONDS = 1.0
# A browser that does not answer must not stay connected.
_CLOSE_SECONDS = 5.0
# From the range for programs. The page must log in again, not connect again.
LOGGED_OUT = 4401


class LiveConnections:
    def __init__(self, logins: LoginStore) -> None:
        self._logins = logins
        # With the login cookie that each one was opened with.
        self._open: dict[web.WebSocketResponse, str] = {}
        self._look_now = asyncio.Event()

    @contextmanager
    def joined(self, connection: web.WebSocketResponse, cookie: str) -> Iterator[None]:
        """For as long as the block runs, a logout closes this connection."""
        self._open[connection] = cookie
        # The logout may have come just after the cookie was checked.
        self.look_now()
        try:
            yield
        finally:
            self._open.pop(connection, None)

    def look_now(self) -> None:
        self._look_now.set()

    async def run(self) -> None:
        """Close what is no longer logged in. A logout touches no download."""
        async with asyncio.TaskGroup() as group:
            while True:
                with suppress(TimeoutError):
                    async with asyncio.timeout(_LOOK_SECONDS):
                        await self._look_now.wait()
                self._look_now.clear()
                # If the database is busy, look again. This must not end the server.
                with suppress(StoreError):
                    for connection in await self._logged_out():
                        # A task each, so that a slow browser delays no other.
                        if self._open.pop(connection, None) is not None:
                            group.create_task(_close(connection))

    async def _logged_out(self) -> list[web.WebSocketResponse]:
        return [
            connection
            for connection, cookie in list(self._open.items())
            if await self._logins.browser_of(cookie) is None
        ]


async def _close(connection: web.WebSocketResponse) -> None:
    # When the time is over, aiohttp cuts the connection.
    with suppress(TimeoutError):
        async with asyncio.timeout(_CLOSE_SECONDS):
            await connection.close(code=LOGGED_OUT, message=b"logged out")
