"""The REST endpoints, on a real server with real downloads."""

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path

import pytest
from aiohttp import web
from api_fakes import Browser, Json, browsing, busy_port
from engine_fakes import FileServer, is_check, random_file
from fakes import FakeNetworks
from link_fakes import SourceAddressBinder, networks

from downloader.api.add import AddRequest, add_download
from downloader.api.output import piece_runs
from downloader.api.server import ServerError, new_link, open_server
from downloader.engine.actions import hold_or_refuse
from downloader.engine.local_linux import linux_system
from downloader.engine.models import DownloadRequest
from downloader.engine.pieces import ShownPiece, ShownState
from downloader.engine.states import DownloadState
from downloader.netif.models import NetworkIdentity
from downloader.netif.source import SystemCommandError


class SlowFiles(FileServer):
    """Sends the data only after `go` is set. Checks are answered at once."""

    def __init__(self, size: int = 600_000) -> None:
        super().__init__(random_file(size), self._wait)
        self.go = asyncio.Event()

    async def _wait(self, request: web.Request, _: int) -> None:
        if not is_check(request):
            await self.go.wait()


@pytest.fixture
async def files() -> SlowFiles:
    return SlowFiles()


@pytest.fixture
async def browser(tmp_path: Path, files: SlowFiles) -> AsyncIterator[Browser]:
    async with browsing(tmp_path, files) as browser:
        yield browser


# --- downloads --------------------------------------------------------------------


async def test_download_from_start_to_history(
    browser: Browser, files: SlowFiles
) -> None:
    added = await browser.add("a.iso")
    number = added["id"]
    assert added["state"] == "queued"
    assert added["total_bytes"] is None
    assert added["name"] == "a.iso"
    assert added["url"].endswith("/a.iso?...")

    running = await browser.until(
        number, lambda found: bool(found["piece_count"] and found["path"])
    )
    assert running["total_bytes"] == len(files.data)
    assert running["done_bytes"] == 0
    assert running["path"].endswith("a.iso.part")
    assert running["in_terminal"] is False
    listed = await browser.ask("GET", "/api/downloads")
    assert [item["id"] for item in listed["downloads"]] == [number]
    assert (await browser.ask("GET", "/api/history"))["downloads"] == []

    files.go.set()
    done = await browser.until_state(number, "completed")
    assert done["done_bytes"] == done["total_bytes"] == len(files.data)
    assert done["error"] is None
    # What a network does now makes no sense for a download that has ended.
    assert {item["status"] for item in done["networks"]} == {None}
    assert Path(done["path"]).read_bytes() == files.data  # noqa: ASYNC240
    # The colours of the pieces are the numbers of the networks.
    known = (await browser.ask("GET", "/api/networks"))["networks"]
    used = {run[3] for run in done["pieces"]}
    assert used <= {item["id"] for item in known}
    assert {run[2] for run in done["pieces"]} == {3}
    assert sum(run[1] for run in done["pieces"]) == done["piece_count"]
    assert (await browser.ask("GET", "/api/downloads"))["downloads"] == []
    history = await browser.ask("GET", "/api/history")
    assert [item["id"] for item in history["downloads"]] == [number]


async def test_secret_part_of_a_link_never_comes_back(browser: Browser) -> None:
    number = (await browser.add())["id"]
    for path in ("/api/downloads", f"/api/downloads/{number}"):
        assert "hidden" not in json.dumps(await browser.ask("GET", path))
    body = {"url": f"{browser.files}/file.bin?token=hidden"}
    found = await browser.ask("POST", "/api/link-check", body)
    assert "hidden" not in json.dumps(found)


async def test_unknown_size_is_null(tmp_path: Path) -> None:
    async def without_length(request: web.Request, _: int) -> web.StreamResponse:
        reply = web.StreamResponse()
        reply.enable_chunked_encoding()
        await reply.prepare(request)
        await reply.write(b"x" * 1000)
        if not is_check(request):
            await asyncio.sleep(0.1)
        return reply

    async with browsing(tmp_path, FileServer(b"", without_length)) as browser:
        number = (await browser.add())["id"]
        found = await browser.until(number, lambda f: f["state"] != "queued")
        assert found["total_bytes"] is None
        found = await browser.until_state(number, "completed")
        # Now it is known, and the complete file counts as one piece.
        assert found["total_bytes"] == found["done_bytes"] == 1000
        assert (found["piece_count"], found["piece_size"]) == (1, 1000)
        assert [run[:3] for run in found["pieces"]] == [[0, 1, 3]]


async def test_pause_resume_cancel_and_retry(
    browser: Browser, files: SlowFiles
) -> None:
    number = (await browser.add())["id"]
    one = f"/api/downloads/{number}"
    await browser.until_state(number, "downloading")
    paused = await browser.ask("POST", f"{one}/pause")
    assert paused["state"] == "paused"
    assert paused["speed"] == 0
    # Asking twice is harmless.
    assert (await browser.ask("POST", f"{one}/pause"))["state"] == "paused"

    error = await browser.ask("POST", f"{one}/retry", status=409)
    assert (error["code"], error["action"]) == ("use_resume", "Resume it instead.")
    error = await browser.ask("DELETE", one, status=409)
    assert error["code"] == "must_cancel"

    body = {"networks": ["net1"]}
    resumed = await browser.ask("POST", f"{one}/resume", body)
    assert resumed["chosen_networks"] == ["net1"]
    error = await browser.ask("POST", f"{one}/resume", status=409)
    assert error["code"] == "already_running"

    running = await browser.until(number, lambda found: found["path"] is not None)
    part = Path(running["path"])
    cancelled = await browser.ask("POST", f"{one}/cancel")
    assert cancelled["download"]["state"] == "cancelled"
    assert cancelled["kept_file"] is None
    assert not part.exists()  # noqa: ASYNC240

    files.go.set()
    # null: every network again.
    again = await browser.ask("POST", f"{one}/retry", {"networks": None})
    assert again["chosen_networks"] is None
    await browser.until_state(number, "completed")
    error = await browser.ask("POST", f"{one}/cancel", status=409)
    assert error["code"] == "already_complete"


async def test_cancel_says_which_file_it_kept(browser: Browser) -> None:
    number = (await browser.add())["id"]
    one = f"/api/downloads/{number}"
    await browser.until(number, lambda found: found["path"] is not None)
    path = Path((await browser.ask("POST", f"{one}/pause"))["path"])
    other = path.with_name("other")
    other.write_bytes(b"mine")
    other.replace(path)
    cancelled = await browser.ask("POST", f"{one}/cancel")
    assert cancelled["kept_file"] == str(path)
    assert path.read_bytes() == b"mine"  # noqa: ASYNC240


async def test_failed_download_says_why(browser: Browser, files: SlowFiles) -> None:
    async def missing(_: web.Request, __: int) -> web.Response:
        return web.Response(status=404)

    files.trick = missing
    number = (await browser.add())["id"]
    failed = await browser.until_state(number, "failed")
    assert failed["error"]["code"] == "link_refused"
    assert "not there" in failed["error"]["message"]
    assert failed["error"]["action"]


async def test_new_link_for_a_paused_download(
    browser: Browser, files: SlowFiles
) -> None:
    number = (await browser.add())["id"]
    one = f"/api/downloads/{number}"
    body = {"url": f"{browser.files}/fresh.bin?token=hidden"}
    await browser.until(number, lambda found: found["path"] is not None)
    error = await browser.ask("PUT", f"{one}/link", body, status=409)
    assert error["code"] == "must_pause"
    await browser.ask("POST", f"{one}/pause")
    changed = await browser.ask("PUT", f"{one}/link", body)
    assert changed["url"].endswith("/fresh.bin?...")
    files.etag = '"v2"'
    error = await browser.ask("PUT", f"{one}/link", body, status=409)
    assert error["code"] == "new_link_refused"


async def test_history_in_pages_and_removal(browser: Browser, files: SlowFiles) -> None:
    files.go.set()
    numbers = [(await browser.add(f"{name}.bin"))["id"] for name in "abc"]
    for number in numbers:
        await browser.until_state(number, "completed")

    async def page(query: str) -> list[int]:
        found = await browser.ask("GET", f"/api/history{query}")
        return [item["id"] for item in found["downloads"]]

    first, second, third = numbers
    assert await page("") == [third, second, first]
    assert await page("?limit=2") == [third, second]
    assert await page(f"?limit=2&before={second}") == [first]
    await browser.ask("DELETE", f"/api/downloads/{first}", status=204)
    assert await browser.ask("DELETE", "/api/history") == {"removed": 2}
    assert await page("") == []
    # The files stay.
    assert len(list(browser.folder.iterdir())) == 3


async def test_download_of_a_terminal(browser: Browser, tmp_path: Path) -> None:
    """The API shows it, but cannot pause it. A killed one is corrected."""
    store = browser.server.store
    record = await store.add(DownloadRequest(browser.files, tmp_path))
    one = f"/api/downloads/{record.id}"
    async with hold_or_refuse(linux_system(tmp_path / "state"), record.id):
        await store.change_state(record.id, DownloadState.CHECKING)
        found = await browser.ask("GET", one)
        assert (found["in_terminal"], found["speed"]) == (True, None)
        error = await browser.ask("POST", f"{one}/pause", status=409)
        assert error["code"] == "in_use"
    # As after a kill: it still says that it is running, but nobody holds it.
    found = await browser.ask("GET", one)
    assert (found["in_terminal"], found["state"]) == (False, "paused")


async def test_killed_download_can_be_resumed_at_once(
    browser: Browser, tmp_path: Path
) -> None:
    store = browser.server.store
    record = await store.add(DownloadRequest(f"{browser.files}/x", browser.folder))
    await store.change_state(record.id, DownloadState.CHECKING)
    await browser.ask("POST", f"/api/downloads/{record.id}/resume")
    await browser.until_state(record.id, "downloading")


# --- file names and folders -------------------------------------------------------


@pytest.mark.parametrize(
    "name", ["../../evil.sh", "/etc/evil.sh", "..\\..\\evil.sh", "a/../../evil.sh"]
)
async def test_server_cannot_choose_the_folder(tmp_path: Path, name: str) -> None:
    files = FileServer(random_file(100_000))

    normal = files.headers

    def headers() -> dict[str, str]:
        quoted = name.replace("\\", "\\\\")
        return {
            **normal(),
            "Content-Disposition": f'attachment; filename="{quoted}"',
        }

    files.headers = headers  # type: ignore[method-assign]
    async with browsing(tmp_path, files) as browser:
        number = (await browser.add())["id"]
        done = await browser.until_state(number, "completed")
        assert Path(done["path"]) == browser.folder / "evil.sh"
    # Neither beside the folder nor above it.
    found = await asyncio.to_thread(lambda: list(tmp_path.rglob("*evil*")))
    assert [path.parent.name for path in found] == ["files"]


async def test_address_cannot_choose_the_folder(browser: Browser) -> None:
    added = await browser.add("%2e%2e%2f%2e%2e%2fevil.sh")
    assert added["name"] == "evil.sh"
    running = await browser.until(added["id"], lambda found: found["path"] is not None)
    assert Path(running["path"]).parent == browser.folder


# --- bad input --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fields", "named"),
    [
        ({"url": None}, "url"),
        ({"url": ""}, "url"),
        ({"url": 7}, "url"),
        ({"url": "ftp://host/file"}, "url"),
        ({"url": "file:///etc/passwd"}, "url"),
        ({"url": "http://user:secret@host/file"}, "url"),
        ({"url": "http://host/\ud800"}, "url"),
        ({"url": "http://host/" + "a" * 9000}, "url"),
        ({"folder": "files"}, "folder"),
        ({"folder": "~/Downloads"}, "folder"),
        ({"folder": "/tmp/../etc"}, "folder"),
        ({"folder": "/tmp\0"}, "folder"),
        ({"folder": "/nothing/here"}, "folder"),
        ({"folder": "/\ud800"}, "folder"),
        ({"folder": "/etc/passwd"}, "folder"),
        ({"folder": None}, "folder"),
        ({"networks": []}, "networks"),
        ({"networks": "wlan0"}, "networks"),
        ({"networks": ["wlan0", 1]}, "networks"),
        ({"networks": ["a" * 65]}, "networks"),
        ({"networks": ["n"] * 65}, "networks"),
        ({"connections": 0}, "connections"),
        ({"connections": 17}, "connections"),
        ({"connections": True}, "connections"),
        ({"connections": 2.0}, "connections"),
        ({"connections": "2"}, "connections"),
        ({"connections": None}, "connections"),
        ({"checksum": "sha256:abc"}, "checksum"),
        ({"checksum": "crc32:12345678"}, "checksum"),
        ({"checksum": 5}, "checksum"),
        ({"speed": 1}, "speed"),
    ],
)
async def test_bad_values_are_refused_by_name(
    browser: Browser, fields: Json, named: str
) -> None:
    body = {"url": f"{browser.files}/a", "folder": str(browser.folder), **fields}
    error = await browser.ask("POST", "/api/downloads", body, status=400)
    assert error["code"] == "invalid_input"
    assert named in error["message"]
    assert "secret" not in error["message"]
    assert (await browser.ask("GET", "/api/downloads"))["downloads"] == []


@pytest.mark.parametrize(
    "data",
    [
        b"{",
        b"[]",
        b'"text"',
        b"null",
        b'{"url": NaN}',
        b"\xff\xfe",
        b"[" * 60_000,
        b'{"connections": ' + b"9" * 60_000 + b"}",
    ],
)
async def test_bad_json_is_refused(browser: Browser, data: bytes) -> None:
    headers = {"Content-Type": "application/json"}
    error = await browser.ask(
        "POST", "/api/downloads", data=data, headers=headers, status=400
    )
    assert error["code"] == "invalid_input"


@pytest.mark.parametrize(
    "kind", ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data"]
)
async def test_only_json_is_read(browser: Browser, kind: str) -> None:
    """Forms of other sites can only send these."""
    headers = {"Content-Type": kind}
    error = await browser.ask(
        "POST", "/api/downloads", data=b"{}", headers=headers, status=415
    )
    assert error["code"] == "not_json"


async def test_large_bodies_are_refused(browser: Browser) -> None:
    headers = {"Content-Type": "application/json"}
    large = b'{"url": "' + b"a" * 70_000 + b'"}'
    error = await browser.ask(
        "POST", "/api/downloads", data=large, headers=headers, status=413
    )
    assert error["code"] == "too_large"

    async def without_length() -> AsyncIterator[bytes]:
        for start in range(0, len(large), 10_000):
            yield large[start : start + 10_000]

    async with browser.session.post(
        f"{browser.server.address}/api/downloads",
        data=without_length(),
        headers={**headers, "Origin": browser.server.address},
    ) as reply:
        assert reply.status == 413
        assert (await reply.json())["error"]["code"] == "too_large"


async def test_unknown_things_have_the_same_format(browser: Browser) -> None:
    error = await browser.ask("GET", "/api/nothing", status=404)
    assert error["code"] == "unknown_address"
    error = await browser.ask("PUT", "/api/history", status=405)
    assert error["code"] == "wrong_method"
    for number in ("9", "0", "999999999999999"):
        error = await browser.ask("GET", f"/api/downloads/{number}", status=404)
        assert error["code"] == "not_found"
    for number in ("-1", "x", "1.5", "9999999999999999", "٣"):
        await browser.ask("GET", f"/api/downloads/{number}", status=404)
    for query in ("before=x", "before=0", "limit=0", "limit=201", "limit=٣"):
        error = await browser.ask("GET", f"/api/history?{query}", status=400)
        assert error["code"] == "invalid_input"


@pytest.mark.parametrize(
    "body",
    [
        {"restart": "yes"},
        {"restart": 1},
        {"same_file": True, "restart": True},
        {"delete_replaced": True},
        {"networks": []},
    ],
)
async def test_bad_resume_options(browser: Browser, body: Json) -> None:
    number = (await browser.add())["id"]
    await browser.ask("POST", f"/api/downloads/{number}/pause")
    await browser.ask("POST", f"/api/downloads/{number}/resume", body, status=400)
    found = await browser.ask("GET", f"/api/downloads/{number}")
    assert found["state"] == "paused"


async def test_unexpected_error_hides_its_text(
    browser: Browser,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Put together here, because a traceback shows the line itself.
    secret = "hid" + "den"

    async def broken() -> None:
        raise RuntimeError(secret)

    monkeypatch.setattr(browser.server.manager, "active", broken)
    error = await browser.ask("GET", "/api/downloads", status=500)
    assert error["code"] == "unexpected"
    shown = json.dumps(error) + capsys.readouterr().err
    assert "RuntimeError" in shown
    assert "hidden" not in shown


# --- networks, limits, link check and settings ------------------------------------


async def test_a_download_says_which_networks_have_an_identity(tmp_path: Path) -> None:
    platform = networks(2)
    source = platform.network_source
    assert isinstance(source, FakeNetworks)
    phone = NetworkIdentity("usb:hash", "Phone")
    source.interfaces[1] = replace(source.interfaces[1], known_as=phone)
    async with browsing(tmp_path, FileServer(random_file()), platform) as browser:
        number = await add_download(
            linux_system(tmp_path / "state"),
            AddRequest(f"{browser.files}/a", browser.folder),
        )
        found = await browser.until_state(number, "completed")
    known = {item["label"]: item["recognised"] for item in found["networks"]}
    assert known == {"net0": False, "Phone": True}


async def test_numbers_and_colours_after_a_restart_of_the_server(
    tmp_path: Path,
) -> None:
    platform = networks(2)
    source = platform.network_source
    assert isinstance(source, FakeNetworks)
    phone = source.interfaces[1]

    def places(found: Json) -> dict[str, tuple[int, int, int]]:
        return {
            item["label"]: (item["number"], item["color"], item["pattern"])
            for item in found["networks"]
        }

    async def trick(request: web.Request, network: int) -> web.StreamResponse | None:
        if network == 1 and not is_check(request):
            await asyncio.sleep(30)
        return None

    server = FileServer(random_file(), trick, pause={0: 0.02})
    async with browsing(tmp_path, server, platform) as browser:
        number = (await browser.add())["id"]
        # The phone has joined, but it is unplugged before it brings anything.
        before = await browser.until(number, lambda found: found["done_bytes"] > 0)
        assert places(before) == {"net0": (1, 0, 0), "net1": (2, 1, 0)}
        source.interfaces.remove(phone)
        await browser.until(
            number,
            lambda found: "disconnected" in [n["status"] for n in found["networks"]],
        )
        await browser.ask("POST", f"/api/downloads/{number}/pause")
    async with browsing(tmp_path, server, platform) as browser:
        after = await browser.ask("GET", f"/api/downloads/{number}")
        assert places(after) == places(before)
        assert [item["pieces"] for item in after["networks"]][1] == 0


async def test_a_network_has_the_colour_that_a_new_download_will_give_it(
    browser: Browser, files: SlowFiles
) -> None:
    files.go.set()

    def looks(networks: list[Json]) -> dict[str, tuple[int, int]]:
        return {item["name"]: (item["color"], item["pattern"]) for item in networks}

    before = looks((await browser.ask("GET", "/api/networks"))["networks"])
    assert before == {"net0": (0, 0), "net1": (1, 0)}
    number = (await browser.add())["id"]
    done = await browser.until_state(number, "completed")
    assert looks(done["networks"]) == before


async def test_limit_follows_a_phone_to_another_name(tmp_path: Path) -> None:
    platform = networks(2)
    source = platform.network_source
    assert isinstance(source, FakeNetworks)
    phone = NetworkIdentity("usb:hash", "Phone")
    source.interfaces[1] = replace(source.interfaces[1], known_as=phone)

    async def limits(browser: Browser) -> dict[str, tuple[str, bool, int | None]]:
        found = (await browser.ask("GET", "/api/networks"))["networks"]
        return {
            item["label"]: (
                item["name"],
                item["connected"],
                item["limit"]["daily_bytes"],
            )
            for item in found
        }

    async with browsing(tmp_path, FileServer(b""), platform) as browser:
        found = (await browser.ask("GET", "/api/networks"))["networks"]
        by_label = {item["label"]: item for item in found}
        assert by_label["Phone"]["recognised"] is True
        assert by_label["net0"]["recognised"] is False
        assert by_label["net0"]["ip"] == "127.0.0.2"
        path = f"/api/networks/{by_label['Phone']['id']}/limit"
        changed = await browser.ask("PUT", path, {"daily_bytes": 2_000_000_000})
        assert changed["limit"] == {
            "daily_bytes": 2_000_000_000,
            "used_today": 0,
            "enforced": False,
        }

    first, second = source.interfaces
    source.interfaces = [replace(second, name="usb7"), first]
    platform = replace(
        platform, binder=SourceAddressBinder({"usb7": second.ip, "net0": first.ip})
    )
    async with browsing(tmp_path, FileServer(b""), platform) as browser:
        assert await limits(browser) == {
            "Phone": ("usb7", True, 2_000_000_000),
            "net0": ("net0", True, None),
        }
    # Still listed, so that the limit can be changed before it is connected.
    del source.interfaces[0]
    async with browsing(tmp_path, FileServer(b""), platform) as browser:
        assert (await limits(browser))["Phone"] == ("usb7", False, 2_000_000_000)
        removed = await browser.ask("PUT", path, {"daily_bytes": None})
        assert removed["limit"]["daily_bytes"] is None


async def test_usage_of_today_is_shown(browser: Browser, files: SlowFiles) -> None:
    files.go.set()
    number = (await browser.add())["id"]
    await browser.until_state(number, "completed")
    found = (await browser.ask("GET", "/api/networks"))["networks"]
    assert sum(item["limit"]["used_today"] for item in found) >= len(files.data)


@pytest.mark.parametrize(
    "body", [{}, {"daily_bytes": 0}, {"daily_bytes": -1}, {"daily_bytes": 2**53}]
)
async def test_bad_limits(browser: Browser, body: Json) -> None:
    await browser.ask("GET", "/api/networks")
    await browser.ask("PUT", "/api/networks/1/limit", body, status=400)
    error = await browser.ask(
        "PUT", "/api/networks/99/limit", {"daily_bytes": 1}, status=404
    )
    assert error["code"] == "not_found"


async def test_link_check(browser: Browser, files: SlowFiles) -> None:
    body = {"url": f"{browser.files}/a.iso?token=hidden"}
    found = await browser.ask("POST", "/api/link-check", body)
    assert found["result"] == "ready_multi"
    assert found["file"]["name"] == "a.iso"
    assert found["file"]["size"] == len(files.data)
    assert [item["name"] for item in found["networks"]] == ["net0", "net1"]
    assert all(item["ranges"] for item in found["networks"])

    found = await browser.ask("POST", "/api/link-check", {"url": "not a link"})
    assert (found["result"], found["url"], found["file"]) == ("invalid_url", None, None)
    assert found["next_step"]


async def test_settings_are_the_defaults_of_new_downloads(
    browser: Browser, tmp_path: Path
) -> None:
    other = tmp_path / "other"
    other.mkdir()
    before = await browser.ask("GET", "/api/settings")
    assert (before["connections"], before["max_running"]) == (2, 3)
    after = await browser.ask("PATCH", "/api/settings", {"folder": str(other)})
    assert after == {**before, "folder": str(other)}
    after = await browser.ask("PATCH", "/api/settings", {"connections": 4})
    assert after == await browser.ask("GET", "/api/settings")
    assert (after["folder"], after["connections"]) == (str(other), 4)

    body = {"url": f"{browser.files}/a"}
    added = await browser.ask("POST", "/api/downloads", body, status=201)
    assert (added["folder"], added["connections"]) == (str(other), 4)


async def test_settings_changed_at_once_are_all_kept(browser: Browser) -> None:
    async with asyncio.TaskGroup() as group:
        for body in ({"connections": 5}, {"max_running": 7}):
            group.create_task(browser.ask("PATCH", "/api/settings", body))
    found = await browser.ask("GET", "/api/settings")
    assert (found["connections"], found["max_running"]) == (5, 7)


@pytest.mark.parametrize(
    "body", [{"max_running": 0}, {"max_running": 21}, {"folder": "x"}, {"port": 1}]
)
async def test_bad_settings_change_nothing(browser: Browser, body: Json) -> None:
    before = await browser.ask("GET", "/api/settings")
    await browser.ask("PATCH", "/api/settings", {"connections": 9, **body}, status=400)
    assert await browser.ask("GET", "/api/settings") == before


def test_piece_runs() -> None:
    waiting = ShownPiece(ShownState.WAITING)
    done, unknown = ShownPiece(ShownState.DONE, 2), ShownPiece(ShownState.DONE, 0)
    pieces = [done, done, unknown, waiting, waiting, waiting, done]
    assert piece_runs(pieces) == [
        (0, 2, 3, 2),
        (2, 1, 3, 0),
        (3, 3, 0, None),
        (6, 1, 3, 2),
    ]
    assert piece_runs([]) == []
    assert piece_runs([waiting] * 10_000) == [(0, 10_000, 0, None)]


# --- starting ---------------------------------------------------------------------


async def test_only_one_server_at_a_time(browser: Browser, tmp_path: Path) -> None:
    number = (await browser.add())["id"]
    await browser.until_state(number, "downloading")
    with pytest.raises(ServerError, match="already running"):
        async with open_server(networks(1), linux_system(tmp_path / "state"), 0):
            pass
    # The second start did not disturb the first one.
    found = await browser.ask("GET", f"/api/downloads/{number}")
    assert found["state"] == "downloading"


async def test_busy_port_is_explained(tmp_path: Path) -> None:
    local = linux_system(tmp_path)
    with busy_port() as other:
        port = other.getsockname()[1]
        with pytest.raises(ServerError, match=f"Port {port} is used"):
            async with open_server(networks(1), local, port):
                pass
    assert not (tmp_path / "splice.db").exists()


async def test_login_needs_a_running_server(tmp_path: Path) -> None:
    with pytest.raises(ServerError, match="not running"):
        await new_link(linux_system(tmp_path))


async def test_no_network_tool_is_no_empty_list(tmp_path: Path) -> None:
    class Broken:
        async def list_interfaces(self) -> list[object]:
            raise SystemCommandError("`ip` is missing.")

    platform = replace(networks(1), network_source=Broken())  # type: ignore[arg-type]
    with pytest.raises(ExceptionGroup) as error:
        async with open_server(platform, linux_system(tmp_path), 0):
            pass
    assert error.group_contains(SystemCommandError)


async def test_stopping_pauses_the_downloads(tmp_path: Path, files: SlowFiles) -> None:
    async with browsing(tmp_path, files) as browser:
        number = (await browser.add())["id"]
        await browser.until_state(number, "downloading")
    async with browsing(tmp_path, files) as browser:
        found = await browser.ask("GET", f"/api/downloads/{number}")
        assert found["state"] == "paused"
