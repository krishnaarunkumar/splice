"""Logging out one browser or all of them, while downloads go on."""

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import aiohttp
import pytest
from aiohttp import web
from api_fakes import Browser, browsing, new_session, one_time_path
from engine_fakes import FileServer, is_check, random_file
from link_fakes import serve
from yarl import URL

from downloader.api import live
from downloader.api.access import COOKIE
from downloader.api.command import run_logout
from downloader.engine.local_linux import linux_system
from downloader.store import logins


class HeldFiles(FileServer):
    """Holds the data back until `go`, so that a download is surely running."""

    def __init__(self) -> None:
        super().__init__(random_file(300_000), self._wait)
        self.go = asyncio.Event()

    async def _wait(self, request: web.Request, _: int) -> None:
        if not is_check(request):
            await self.go.wait()


@pytest.fixture
async def files() -> HeldFiles:
    return HeldFiles()


@pytest.fixture
async def browser(tmp_path: Path, files: HeldFiles) -> AsyncIterator[Browser]:
    async with browsing(tmp_path, files) as browser:
        yield browser


@asynccontextmanager
async def second_browser(first: Browser) -> AsyncIterator[Browser]:
    async with new_session(await first.server.store.logins.new_session()) as session:
        yield Browser(session, first.server, first.files, first.folder)


def cookie_of(browser: Browser) -> str:
    address = URL(browser.server.address)
    return browser.session.cookie_jar.filter_cookies(address)[COOKIE].value


@asynccontextmanager
async def live_page(
    browser: Browser,
) -> AsyncIterator[aiohttp.ClientWebSocketResponse]:
    """A page with live updates. It has its snapshot, so the connection works."""
    async with browser.live() as page:
        assert (await page.receive_json(timeout=4))["type"] == "snapshot"
        yield page


async def closed_with(page: aiohttp.ClientWebSocketResponse) -> int | None:
    """Changes may still arrive before the end."""
    async with asyncio.timeout(4):
        while (message := await page.receive()).type is aiohttp.WSMsgType.TEXT:
            pass
    assert message.type is aiohttp.WSMsgType.CLOSE
    assert isinstance(message.data, int)
    return message.data


async def is_open(page: aiohttp.ClientWebSocketResponse) -> bool:
    # Longer than the time between two looks at the logins.
    try:
        async with asyncio.timeout(1.3):
            while (await page.receive()).type is aiohttp.WSMsgType.TEXT:
                pass
    except TimeoutError:
        return True
    return False


async def running_download(browser: Browser) -> int:
    number: int = (await browser.add())["id"]
    await browser.until(
        number, lambda found: found["state"] == "downloading" and found["path"]
    )
    return number


async def finish(browser: Browser, files: HeldFiles, number: int) -> None:
    """It was never stopped: that would have been a second link check."""
    found = await browser.ask("GET", f"/api/downloads/{number}")
    assert found["state"] == "downloading"
    files.go.set()
    await browser.until_state(number, "completed")
    assert len([1 for _, _, asked in files.requests if asked == "bytes=0-0"]) == 2


# --- one browser ------------------------------------------------------------------


async def test_logout_of_one_browser(browser: Browser, files: HeldFiles) -> None:
    number = await running_download(browser)
    copied = cookie_of(browser)
    async with (
        second_browser(browser) as other,
        live_page(browser) as page,
        live_page(browser) as page_in_another_tab,
        live_page(other) as other_page,
    ):
        await browser.ask("POST", "/api/logout", status=204)
        assert await closed_with(page) == live.LOGGED_OUT
        assert await closed_with(page_in_another_tab) == live.LOGGED_OUT

        assert COOKIE not in {c.key for c in browser.session.cookie_jar}
        await browser.ask("GET", "/api/downloads", status=401)
        await browser.ask("POST", "/api/logout", status=401)
        # A copy of the cookie is useless too.
        headers = {"Cookie": f"{COOKIE}={copied}"}
        await browser.ask("GET", "/api/downloads", status=401, headers=headers)

        assert await is_open(other_page)
        await finish(other, files, number)


async def test_logout_needs_our_own_page(browser: Browser) -> None:
    for origin in ("", "http://evil.example"):
        await browser.ask("POST", "/api/logout", status=403, headers={"Origin": origin})
    await browser.ask("GET", "/api/logout", status=405)
    await browser.ask("GET", "/api/downloads")


async def test_new_login_keeps_the_browser_together(browser: Browser) -> None:
    """Pages from before a second login are closed by a logout too."""
    old = cookie_of(browser)
    async with live_page(browser) as page:
        path = await one_time_path(browser.server)
        async with browser.session.get(browser.server.address + path) as reply:
            assert reply.status == 200
        assert cookie_of(browser).partition(".")[0] == old.partition(".")[0]
        await browser.ask("POST", "/api/logout", status=204)
        assert await closed_with(page) == live.LOGGED_OUT


async def test_login_after_a_logout(browser: Browser) -> None:
    await browser.ask("POST", "/api/logout", status=204)
    path = await one_time_path(browser.server)
    async with browser.session.get(browser.server.address + path) as reply:
        assert reply.status == 200
    await browser.ask("GET", "/api/downloads")


# --- every browser ----------------------------------------------------------------


async def test_logout_of_every_browser_while_the_server_runs(
    browser: Browser,
    files: HeldFiles,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    number = await running_download(browser)
    unused = await one_time_path(browser.server)
    async with (
        second_browser(browser) as other,
        live_page(browser) as page,
        live_page(other) as other_page,
    ):
        # In a thread with an event loop of its own, like another program.
        local = linux_system(tmp_path / "state")
        assert await asyncio.to_thread(run_logout, local) == 0
        assert "Every browser is logged out" in capsys.readouterr().out
        for each in (browser, other):
            await each.ask("GET", "/api/downloads", status=401)
        for each_page in (page, other_page):
            assert await closed_with(each_page) == live.LOGGED_OUT

    # Somebody may have seen the old link.
    async with browser.session.get(browser.server.address + unused) as reply:
        assert reply.status == 401
    async with second_browser(browser) as again:
        await finish(again, files, number)


def test_logout_without_a_server(tmp_path: Path) -> None:
    assert run_logout(linux_system(tmp_path)) == 0


async def test_logout_lasts_after_a_restart(tmp_path: Path, files: HeldFiles) -> None:
    async with browsing(tmp_path, files) as browser:
        copied = cookie_of(browser)
        await browser.ask("POST", "/api/logout", status=204)
    async with browsing(tmp_path, files, logged_in=False) as browser:
        headers = {"Cookie": f"{COOKIE}={copied}"}
        await browser.ask("GET", "/api/downloads", status=401, headers=headers)


# --- details ----------------------------------------------------------------------


async def test_cookie_cannot_be_changed(browser: Browser) -> None:
    logins = browser.server.store.logins
    cookie = cookie_of(browser)
    name, end, signature = cookie.split(".")
    assert await logins.browser_of(cookie) == name
    for wrong in (
        f"{name}x.{end}.{signature}",
        f"{name}.{int(end) + 1}.{signature}",
        f"{name}.{end}.{signature[:-1]}",
        f"{name}.{end}",
    ):
        assert await logins.browser_of(wrong) is None


async def test_login_ends_by_itself(
    browser: Browser, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = browser.server.store.logins
    cookie = await store.new_session()
    await store.log_out("old")
    end = time.time() + logins.SESSION_SECONDS + 5
    with monkeypatch.context() as patched:
        patched.setattr(time, "time", lambda: end)
        assert await store.browser_of(cookie) is None
        # Entries of cookies that have ended are cleaned up.
        await store.log_out("new")
        settings = browser.server.store.settings
        assert await settings.get("logged_out:old") is None
        assert await settings.get("logged_out:new") is not None


async def test_browser_that_does_not_answer_is_cut_off(
    browser: Browser, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(live, "_CLOSE_SECONDS", 0.2)
    ended = asyncio.Event()

    async def handle(request: web.Request) -> web.StreamResponse:
        connection = web.WebSocketResponse()
        await connection.prepare(request)
        with browser.server.live.joined(connection, cookie_of(browser)):
            async for _ in connection:
                pass
        ended.set()
        return connection

    async with serve(handle) as address, browser.session.ws_connect(address):
        # This page never reads, so it never answers the closing message.
        async with second_browser(browser) as other, live_page(other) as other_page:
            await browser.server.store.logins.log_out_all()
            assert await closed_with(other_page) == live.LOGGED_OUT
        async with asyncio.timeout(3):
            await ended.wait()
