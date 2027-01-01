"""`make dev`: the page of Vite may use the server, and nobody else gets in through it.

These tests start the real Vite with the real configuration in front of a real server.
"""

import asyncio
import os
import signal
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import aiohttp
import pytest
from aiohttp import WSServerHandshakeError
from api_fakes import Browser, browsing, raw_request
from engine_fakes import FileServer

WEB = Path(__file__).parent.parent / "web"


@dataclass(frozen=True)
class DevPage:
    browser: Browser
    port: int

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    async def change_settings(self, address: str, origin: str | None) -> int:
        """A request that changes something, with the cookie of the browser."""
        async with self.browser.session.patch(
            f"{address}/api/settings",
            json={"max_running": 5},
            headers={} if origin is None else {"Origin": origin},
        ) as reply:
            return reply.status

    async def max_running(self) -> int:
        found = await self.browser.ask("GET", "/api/settings")
        number: int = found["max_running"]
        return number


def free_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as listening:
        port: int = listening.getsockname()[1]
        return port


@asynccontextmanager
async def vite(splice_port: int) -> AsyncIterator[int]:
    port = free_port()
    process = await asyncio.create_subprocess_exec(
        "node", "node_modules/vite/bin/vite.js", "--port", str(port), "--strictPort",
        cwd=WEB,
        env={**os.environ, "SPLICE_PORT": str(splice_port), "NO_COLOR": "1"},
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
    )  # fmt: skip
    assert process.stdout is not None
    try:
        text = ""
        async with asyncio.timeout(30):
            while "Local:" not in text:
                line = await process.stdout.readline()
                assert line, f"Vite did not start. Was `make setup` run?\n{text}"
                text += line.decode()
        yield port
    finally:
        if process.returncode is None:
            process.send_signal(signal.SIGTERM)
        await process.communicate()


@pytest.fixture
async def page(tmp_path: Path) -> AsyncIterator[DevPage]:
    async with (
        browsing(tmp_path, FileServer(b"")) as browser,
        vite(browser.server.port) as port,
    ):
        yield DevPage(browser, port)


async def first_message(page: DevPage, address: str, origin: str | None) -> str:
    async with page.browser.session.ws_connect(
        f"{address}/api/live", origin=origin
    ) as live:
        kind: str = (await live.receive_json(timeout=5))["type"]
        return kind


async def test_development_page_works(page: DevPage) -> None:
    session = page.browser.session
    async with session.get(page.address) as reply:
        assert "/@vite/client" in await reply.text()
    async with session.get(f"{page.address}/api/networks") as reply:
        assert reply.status == 200
        assert len((await reply.json())["networks"]) == 2
    assert await page.change_settings(page.address, page.address) == 200
    assert await page.max_running() == 5
    assert await first_message(page, page.address, page.address) == "snapshot"


async def test_other_sites_are_refused_through_vite(page: DevPage) -> None:
    others = [
        None,
        "null",
        "http://evil.example",
        "http://127.0.0.1",
        "http://127.0.0.1:3000",
        # Look nearly like the page of Vite.
        f"http://localhost:{page.port}",
        f"https://127.0.0.1:{page.port}",
        f"http://127.0.0.1:{page.port}.evil.example",
        f"http://127.0.0.1:{page.port}0",
    ]
    for origin in others:
        assert await page.change_settings(page.address, origin) == 403, origin
    # Afterwards, because Vite closes the connection of a refused WebSocket.
    for origin in others:
        with pytest.raises(WSServerHandshakeError) as error:
            await first_message(page, page.address, origin)
        assert error.value.status == 403, origin
    assert await page.max_running() == 3


async def test_other_sites_cannot_read_through_vite(page: DevPage) -> None:
    session, headers = page.browser.session, {"Origin": "http://127.0.0.1:3000"}
    async with session.get(f"{page.address}/api/networks", headers=headers) as reply:
        assert reply.status == 403
        assert "Access-Control-Allow-Origin" not in reply.headers
    # What a browser asks before it sends a request with JSON to another site.
    asked = {**headers, "Access-Control-Request-Method": "PATCH"}
    async with session.options(f"{page.address}/api/settings", headers=asked) as reply:
        assert reply.status == 403
        assert "Access-Control-Allow-Origin" not in reply.headers


async def test_outside_name_for_this_computer_is_refused(page: DevPage) -> None:
    """A site can let its own name point to 127.0.0.1. Then its Host gives it away."""
    (cookie,) = page.browser.session.cookie_jar
    lines = [
        f"Host: evil.example:{page.port}",
        f"Origin: {page.address}",
        f"Cookie: {cookie.key}={cookie.value}",
    ]
    answer = await raw_request(page.port, "GET /api/networks HTTP/1.1", *lines)
    assert answer.startswith("HTTP/1.1 403")
    live = [
        "Connection: Upgrade",
        "Upgrade: websocket",
        "Sec-WebSocket-Version: 13",
        "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==",
    ]
    reader, writer = await asyncio.open_connection("127.0.0.1", page.port)
    try:
        request = ["GET /api/live HTTP/1.1", *lines, *live, "", ""]
        writer.write("\r\n".join(request).encode())
        async with asyncio.timeout(5):
            assert b"403" in await reader.readline()
    finally:
        writer.close()
        await writer.wait_closed()


async def test_login_is_still_needed(page: DevPage) -> None:
    async with (
        aiohttp.ClientSession() as stranger,
        stranger.get(f"{page.address}/api/networks") as reply,
    ):
        assert reply.status == 401


async def test_real_server_does_not_know_the_page_of_vite(page: DevPage) -> None:
    """The check in the real app is as strict as before."""
    real = page.browser.server.address
    assert await page.change_settings(real, page.address) == 403
    with pytest.raises(WSServerHandshakeError) as error:
        await first_message(page, real, page.address)
    assert error.value.status == 403
    assert await page.change_settings(real, real) == 200
