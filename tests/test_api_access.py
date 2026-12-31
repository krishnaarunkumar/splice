"""Who may use the API: the login, the cookie, and the Host and Origin checks."""

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from api_fakes import Browser, browsing, new_session, one_time_path, raw_request
from engine_fakes import FileServer, random_file

from downloader.api.access import COOKIE
from downloader.api.server import new_link
from downloader.engine.local_linux import linux_system
from downloader.store import logins


@pytest.fixture
async def stranger(tmp_path: Path) -> AsyncIterator[Browser]:
    """A browser that is not logged in."""
    files = FileServer(random_file(100_000))
    async with browsing(tmp_path, files, logged_in=False) as browser:
        yield browser


@pytest.fixture
async def browser(tmp_path: Path) -> AsyncIterator[Browser]:
    async with browsing(tmp_path, FileServer(random_file(100_000))) as browser:
        yield browser


# --- the login --------------------------------------------------------------------


async def open_page(browser: Browser, path: str) -> tuple[int, str]:
    async with browser.session.get(browser.server.address + path) as reply:
        return reply.status, await reply.text()


async def test_login_link_works_once(stranger: Browser) -> None:
    path = await one_time_path(stranger.server)
    address = stranger.server.address + path
    async with stranger.session.get(address, allow_redirects=False) as reply:
        assert reply.status == 303
        # The token leaves the address bar at once.
        assert reply.headers["Location"] == "/"
        cookie = reply.cookies[COOKIE]
        assert cookie["httponly"]
        assert cookie["samesite"] == "Strict"
        assert cookie["path"] == "/"
        assert cookie["domain"] == ""
    assert "you are logged in" in (await open_page(stranger, "/"))[1]
    await stranger.ask("GET", "/api/downloads")
    # The same browser may open its old link again.
    assert (await open_page(stranger, path))[0] == 200

    async with new_session(None) as session:
        other = Browser(session, stranger.server, "", stranger.folder)
        status, text = await open_page(other, path)
        assert status == 401
        assert "splice login" in text
        await other.ask("GET", "/api/downloads", status=401)


async def test_two_browsers_cannot_use_one_link(stranger: Browser) -> None:
    path = await one_time_path(stranger.server)
    async with new_session(None) as session:
        other = Browser(session, stranger.server, "", stranger.folder)
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(open_page(b, path)) for b in (stranger, other)]
    assert sorted(task.result()[0] for task in tasks) == [200, 401]


async def test_wrong_token_does_not_use_up_the_link(stranger: Browser) -> None:
    path = await one_time_path(stranger.server)
    for wrong in ("/login", "/login?token=", "/login?token=%ff", f"{path}x"):
        assert (await open_page(stranger, wrong))[0] == 401
    assert (await open_page(stranger, path))[0] == 200


def cookies_of_others(size: int) -> dict[str, str]:
    """What other programs on 127.0.0.1 saved, in cookies of the usual size.

    As a header, because the cookie jar of the test client never sends more than 8 KB.
    """
    cookies = (f"other{number}={'x' * 4000}" for number in range(size // 4000))
    return {"Cookie": "; ".join(cookies)}


async def test_cookies_of_other_programs_do_no_harm(stranger: Browser) -> None:
    # aiohttp alone refuses more than about 8 KB.
    others = cookies_of_others(60_000)
    address = stranger.server.address + await one_time_path(stranger.server)
    async with stranger.session.get(address, headers=others) as reply:
        assert reply.status == 200
        assert "you are logged in" in await reply.text()
    await stranger.ask("GET", "/api/downloads", headers=others)


# The second is all that a browser keeps for one address.
@pytest.mark.parametrize("size", [80_000, 180 * 4096])
async def test_too_many_cookies_are_explained(stranger: Browser, size: int) -> None:
    path = await one_time_path(stranger.server)
    others = cookies_of_others(size)
    for page in ("/", path):
        address = stranger.server.address + page
        async with stranger.session.get(address, headers=others) as reply:
            assert reply.status == 431
            assert reply.content_type == "text/html"
            assert reply.headers["Cache-Control"] == "no-store"
            assert "Clear the cookies for this address" in await reply.text()
    error = await stranger.ask("GET", "/api/downloads", status=431, headers=others)
    assert error["code"] == "too_many_cookies"
    assert "Clear the cookies" in error["action"]
    # The link was not used up.
    assert (await open_page(stranger, path))[0] == 200


async def test_only_the_newest_link_works(stranger: Browser) -> None:
    old = await one_time_path(stranger.server)
    new = await one_time_path(stranger.server)
    assert (await open_page(stranger, old))[0] == 401
    assert (await open_page(stranger, new))[0] == 200


async def test_link_becomes_too_old(
    stranger: Browser, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = await one_time_path(stranger.server)
    later = time.time() + logins.LINK_SECONDS + 1
    with monkeypatch.context() as patched:
        patched.setattr(time, "time", lambda: later)
        assert (await open_page(stranger, path))[0] == 401


async def test_only_looking_does_not_use_up_the_link(stranger: Browser) -> None:
    path = await one_time_path(stranger.server)
    async with stranger.session.head(stranger.server.address + path) as reply:
        assert reply.status == 401
    assert (await open_page(stranger, path))[0] == 200


async def test_new_link_while_a_download_runs(browser: Browser, tmp_path: Path) -> None:
    """`splice login` uses the database, as another program would."""
    number = (await browser.add())["id"]
    link = await new_link(linux_system(tmp_path / "state"))
    async with new_session(None) as session, session.get(link) as reply:
        assert reply.status == 200
        assert "you are logged in" in await reply.text()
    await browser.until_state(number, "completed")


async def test_login_survives_a_restart(tmp_path: Path) -> None:
    files = FileServer(b"")
    async with browsing(tmp_path, files) as first:
        cookie = await first.server.store.logins.new_session()
    async with browsing(tmp_path, files, logged_in=False) as second:
        second.session.cookie_jar.update_cookies({COOKIE: cookie})
        await second.ask("GET", "/api/downloads")


async def test_database_holds_no_usable_link(stranger: Browser, tmp_path: Path) -> None:
    token = (await one_time_path(stranger.server)).partition("token=")[2]
    for file in (tmp_path / "state").iterdir():
        if file.is_file():
            assert token.encode() not in file.read_bytes()


# --- the cookie -------------------------------------------------------------------


@pytest.mark.parametrize(
    "cookie",
    [None, "", "wrong", ".", "a.b.c", "a..", "a.99999999999.0", "\u00e9.1.\u00e9"],
)
async def test_everything_needs_the_cookie(
    stranger: Browser, cookie: str | None
) -> None:
    headers = {} if cookie is None else {"Cookie": f"{COOKIE}={cookie}"}
    for method, path in (
        ("GET", "/api/networks"),
        ("GET", "/api/downloads"),
        ("POST", "/api/downloads"),
        ("DELETE", "/api/history"),
        ("PATCH", "/api/settings"),
        # A stranger does not even learn which addresses exist.
        ("GET", "/api/nothing"),
    ):
        error = await stranger.ask(method, path, status=401, headers=headers)
        assert error["code"] == "not_logged_in"
        assert "splice login" in error["action"]
    assert (await open_page(stranger, "/"))[0] == 401


# --- Host and Origin --------------------------------------------------------------


async def test_other_hosts_are_refused(browser: Browser) -> None:
    port = browser.server.port
    for host in (
        "evil.example",
        f"evil.example:{port}",
        "127.0.0.1",
        f"127.0.0.1:{port + 1}",
        f"127.0.0.1.evil.example:{port}",
    ):
        for path in ("/", "/login", "/api/downloads"):
            error = await browser.ask("GET", path, status=403, headers={"Host": host})
            assert error["code"] == "wrong_host"


async def test_missing_or_double_host_is_refused(browser: Browser) -> None:
    port = browser.server.port
    assert " 403 " in await raw_request(port, "GET / HTTP/1.0")
    own = f"Host: 127.0.0.1:{port}"
    reply = await raw_request(port, "GET / HTTP/1.1", own, "Host: evil.example")
    # aiohttp itself may refuse it already.
    assert " 200 " not in reply
    assert " 401 " not in reply


async def test_localhost_is_a_name_for_us(browser: Browser) -> None:
    host = f"localhost:{browser.server.port}"
    headers = {"Host": host, "Origin": f"http://{host}"}
    await browser.ask("GET", "/api/settings", headers=headers)
    await browser.ask("PATCH", "/api/settings", {"connections": 3}, headers=headers)


async def test_other_origins_are_refused(browser: Browser) -> None:
    port = browser.server.port
    for origin in (
        "http://evil.example",
        "null",
        f"https://127.0.0.1:{port}",
        f"http://127.0.0.1:{port + 1}",
        # Another name for us, but not the one in Host.
        f"http://localhost:{port}",
    ):
        for method in ("GET", "POST"):
            error = await browser.ask(
                method, "/api/downloads", status=403, headers={"Origin": origin}
            )
            assert error["code"] == "wrong_origin"


async def test_changes_need_an_origin(browser: Browser) -> None:
    none = {"Origin": ""}
    await browser.ask("GET", "/api/downloads", headers=none)
    for method, path in (("POST", "/api/downloads"), ("DELETE", "/api/history")):
        error = await browser.ask(method, path, status=403, headers=none)
        assert error["code"] == "wrong_origin"


async def test_every_reply_has_the_safety_headers(browser: Browser) -> None:
    for path in ("/", "/login", "/api/downloads", "/api/nothing"):
        async with browser.session.get(browser.server.address + path) as reply:
            headers = reply.headers
            assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
            assert headers["X-Content-Type-Options"] == "nosniff"
            assert headers["Referrer-Policy"] == "no-referrer"
            assert not [name for name in headers if name.startswith("Access-Control")]


async def test_listens_only_on_this_computer(browser: Browser) -> None:
    # 127.0.0.2 is this computer too, so a server on every address would answer.
    with pytest.raises(OSError, match=r"refused|failed"):
        await asyncio.open_connection("127.0.0.2", browser.server.port)
