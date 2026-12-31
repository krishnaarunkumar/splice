"""A real server on a free port, and a browser that can lie about itself."""

import asyncio
import socket
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path
from typing import Any

import aiohttp
from engine_fakes import QUICK, FileServer
from link_fakes import networks, serve
from yarl import URL

from downloader.api.access import COOKIE
from downloader.api.server import Server, login_link, open_server
from downloader.engine.local_linux import linux_system
from downloader.netif.source import Platform

type Json = dict[str, Any]


@dataclass
class Browser:
    """Sends what a page of the server would send, unless a test says otherwise."""

    session: aiohttp.ClientSession
    server: Server
    # Where the test files come from.
    files: str
    folder: Path

    async def ask(
        self,
        method: str,
        path: str,
        body: object = None,
        *,
        status: int = HTTPStatus.OK,
        headers: dict[str, str] | None = None,
        data: bytes | None = None,
    ) -> Any:
        """The JSON of the reply. An error comes back without its outer `error`."""
        sent = {"Origin": self.server.address, **(headers or {})}
        async with self.session.request(
            method,
            self.server.address + path,
            json=body,
            data=data,
            headers={name: value for name, value in sent.items() if value},
        ) as reply:
            text = await reply.text()
            assert reply.status == status, text
            assert reply.headers["Cache-Control"] == "no-store"
            if status == HTTPStatus.NO_CONTENT:
                return None
            assert reply.content_type == "application/json", text
            found = await reply.json()
            if status < HTTPStatus.BAD_REQUEST:
                return found
            assert set(found) == {"error"}
            assert set(found["error"]) == {"code", "message", "action"}
            return found["error"]

    async def add(self, name: str = "file.bin", **fields: object) -> Json:
        body = {
            "url": f"{self.files}/{name}?token=hidden",
            "folder": str(self.folder),
            **fields,
        }
        added: Json = await self.ask(
            "POST", "/api/downloads", body, status=HTTPStatus.CREATED
        )
        return added

    @asynccontextmanager
    async def live(
        self, origin: str | None = None
    ) -> AsyncIterator[aiohttp.ClientWebSocketResponse]:
        """An open page. An empty origin sends none, as programs do."""
        address = self.server.address
        async with self.session.ws_connect(
            f"{address}/api/live", origin=address if origin is None else origin or None
        ) as page:
            yield page

    async def until(self, number: int, check: Callable[[Json], bool]) -> Json:
        async with asyncio.timeout(10):
            while True:
                found: Json = await self.ask("GET", f"/api/downloads/{number}")
                if check(found):
                    return found
                await asyncio.sleep(0.01)

    async def until_state(self, number: int, state: str) -> Json:
        return await self.until(number, lambda found: found["state"] == state)


def new_session(cookie: str | None) -> aiohttp.ClientSession:
    # The normal cookie jar keeps no cookies for an IP address.
    jar = aiohttp.CookieJar(unsafe=True)
    if cookie is not None:
        # With a host, as from the server. Otherwise the server could not delete it.
        jar.update_cookies({COOKIE: cookie}, URL("http://127.0.0.1/"))
    return aiohttp.ClientSession(cookie_jar=jar)


@asynccontextmanager
async def browsing(
    tmp_path: Path,
    files: FileServer,
    platform: Platform | None = None,
    *,
    logged_in: bool = True,
) -> AsyncIterator[Browser]:
    folder = tmp_path / "files"
    folder.mkdir(exist_ok=True)
    async with (
        serve(files.handle) as base,
        open_server(
            platform or networks(2),
            linux_system(tmp_path / "state"),
            0,
            # Nothing listens there, so no test asks the real internet.
            check_url="http://127.0.0.1:9/",
            limits=QUICK,
        ) as server,
    ):
        cookie = await server.store.logins.new_session() if logged_in else None
        async with new_session(cookie) as session:
            yield Browser(session, server, base, folder)


async def one_time_path(server: Server) -> str:
    return (await login_link(server.store, server.port)).removeprefix(server.address)


async def raw_request(port: int, *lines: str) -> str:
    """For requests that an HTTP library refuses to send."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        writer.write("\r\n".join([*lines, "Connection: close", "", ""]).encode())
        async with asyncio.timeout(5):
            return (await reader.read()).decode()
    finally:
        writer.close()
        await writer.wait_closed()


def busy_port() -> socket.socket:
    return socket.create_server(("127.0.0.1", 0))
