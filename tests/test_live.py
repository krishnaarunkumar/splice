"""The live updates: a snapshot first, then only changes, and never waiting."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from datetime import date
from pathlib import Path

import aiohttp
import pytest
from aiohttp import WSCloseCode, WSServerHandshakeError, web
from api_fakes import Browser, Json, browsing
from engine_fakes import FileServer, is_check, random_file

from downloader.api import updates
from downloader.api.output import changed_runs
from downloader.engine.actions import hold_or_refuse
from downloader.engine.local_linux import linux_system
from downloader.engine.models import DownloadRequest, FileVersion
from downloader.engine.pieces import ShownPiece, ShownState
from downloader.engine.states import DownloadState
from downloader.netif.models import NetworkInterface, NetworkType
from downloader.store.downloads import DownloadStore
from downloader.store.models import PartRecord, Usage


class HeldFiles(FileServer):
    """Sends the data only after `go` is set. Checks are answered at once."""

    def __init__(self) -> None:
        super().__init__(random_file(3_000_000), self._wait)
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


class Dashboard:
    """Does with the messages what docs/api.md tells a page to do."""

    def __init__(self, page: aiohttp.ClientWebSocketResponse) -> None:
        self.page = page
        self.number = -1
        self.networks: list[Json] = []
        self.downloads: dict[int, Json] = {}
        self.messages: list[Json] = []
        self.gone: dict[int, Json | None] = {}

    async def read(self) -> Json:
        message: Json = await self.page.receive_json(timeout=5)
        self.messages.append(message)
        if message["type"] == "snapshot":
            self.downloads = {}
        else:
            assert message["type"] == "changes"
            assert message["seq"] == self.number + 1
        self.number = message["seq"]
        self.networks = message.get("networks", self.networks)
        for change in message.get("downloads", []):
            self._apply(change)
        for number in message.get("gone", []):
            self.gone[number] = self.downloads.pop(number, None)
        return message

    def _apply(self, change: Json) -> None:
        shown = self.downloads.setdefault(change["id"], {})
        runs = change.pop("pieces", None)
        if "piece_count" in change:
            shown["map"] = [None] * change["piece_count"]
        shown.update(change)
        for first, count, *look in runs or []:
            shown["map"][first : first + count] = [look] * count

    async def until(self, check: Callable[[], object]) -> None:
        async with asyncio.timeout(10):
            while not check():
                await self.read()

    def state(self, number: int) -> object:
        return self.downloads.get(number, {}).get("state")


async def save_progress(
    store: DownloadStore, number: int, pieces: list[int], saved: int
) -> None:
    network = NetworkInterface("wlan9", "10.0.0.9", None, NetworkType.WIFI)
    known = await store.networks.remember(network)
    usage = Usage(known.id, date(2026, 1, 1), bytes_used=saved, saved_bytes=saved)
    await store.save_progress(number, dict.fromkeys(pieces, known.id), [usage])


def as_shown(found: Json) -> Json:
    """The reply of the REST endpoint, in the form that a dashboard keeps."""
    pieces = [look for _, count, *look in found.pop("pieces") for _ in range(count)]
    return {**found, "map": pieces}


# --- what a page sees -------------------------------------------------------------


async def test_changes_lead_to_the_same_picture(
    browser: Browser, files: HeldFiles
) -> None:
    async with browser.live() as page:
        seen = Dashboard(page)
        first = await seen.read()
        assert first["type"] == "snapshot"
        assert first["downloads"] == []
        assert {item["name"] for item in first["networks"]} == {"net0", "net1"}

        number = (await browser.add())["id"]
        await seen.until(lambda: seen.downloads.get(number, {}).get("piece_count"))
        # Colours while a piece is fetched, before anything is saved.
        await seen.until(
            lambda: any(look[0] == 1 for look in seen.downloads[number]["map"])
        )
        assert {look[1] for look in seen.downloads[number]["map"] if look[0] == 1} <= {
            item["id"] for item in seen.networks
        }

        paused = await browser.ask("POST", f"/api/downloads/{number}/pause")
        await seen.until(lambda: seen.state(number) == "paused")
        assert paused["state"] == "paused"
        found = await browser.ask("GET", f"/api/downloads/{number}")
        assert seen.downloads[number] == as_shown(found)

        files.go.set()
        await browser.ask("POST", f"/api/downloads/{number}/resume")
        await seen.until(lambda: number in seen.gone)
        # The last message about it shows how it ended.
        last = seen.gone[number]
        found = await browser.ask("GET", f"/api/downloads/{number}")
        assert found["state"] == "completed"
        assert last == as_shown(found)
    assert "hidden" not in json.dumps(seen.messages)
    # Only what changed: what never changes was sent once.
    sent = [change for m in seen.messages for change in m.get("downloads", [])]
    assert len(sent) > 2
    assert len([1 for change in sent if "created_at" in change]) == 1


async def test_quick_download_is_not_missed(
    browser: Browser, files: HeldFiles, monkeypatch: pytest.MonkeyPatch
) -> None:
    files.go.set()
    async with browser.live() as page:
        seen = Dashboard(page)
        await seen.read()
        # So that it begins and ends between two looks.
        monkeypatch.setattr(updates, "_LOOK_SECONDS", 2.0)
        await asyncio.sleep(0.3)
        number = (await browser.add())["id"]
        await seen.until(lambda: number in seen.gone)
        last = seen.gone[number]
        assert last is not None
        assert last["state"] == "completed"
        assert [m for m in seen.messages if "downloads" in m][-1].get("gone") == [
            number
        ]


async def test_silent_while_nothing_changes(browser: Browser) -> None:
    async with browser.live() as page:
        seen = Dashboard(page)
        await seen.read()
        # The internet check of the networks ends after a moment.
        await seen.until(
            lambda: all(n["reachability"] != "checking" for n in seen.networks)
        )
        with pytest.raises(TimeoutError):
            await page.receive(timeout=1.5)


async def test_reconnected_page_gets_everything(
    browser: Browser, files: HeldFiles
) -> None:
    async with browser.live() as page:
        await Dashboard(page).read()
    number = (await browser.add())["id"]
    await browser.until(number, lambda found: bool(found["piece_count"]))
    async with browser.live() as page, browser.live() as other:
        for seen in (Dashboard(page), Dashboard(other)):
            first = await seen.read()
            assert first["type"] == "snapshot"
            assert seen.downloads[number]["piece_count"] == len(
                seen.downloads[number]["map"]
            )
            assert None not in seen.downloads[number]["map"]
    files.go.set()
    await browser.until_state(number, "completed")


async def test_removed_download_goes_without_a_last_state(browser: Browser) -> None:
    number = (await browser.add())["id"]
    await browser.until_state(number, "downloading")
    await browser.ask("POST", f"/api/downloads/{number}/pause")
    async with browser.live() as page:
        seen = Dashboard(page)
        await seen.until(lambda: seen.state(number) == "paused")
        # Another program may do this. The API wants a cancel first.
        await browser.server.store.remove(number)
        await seen.until(lambda: number in seen.gone)
        assert all("downloads" not in m for m in seen.messages if m.get("gone"))


async def test_download_of_a_terminal_moves(browser: Browser, tmp_path: Path) -> None:
    store = browser.server.store
    record = await store.add(DownloadRequest("http://a.test/x.bin", browser.folder))
    async with (
        hold_or_refuse(linux_system(tmp_path / "state"), record.id),
        browser.live() as page,
    ):
        await store.change_state(record.id, DownloadState.CHECKING)
        await store.change_state(record.id, DownloadState.DOWNLOADING)
        seen = Dashboard(page)
        await seen.until(lambda: seen.state(record.id) == "downloading")
        shown = seen.downloads[record.id]
        assert (shown["in_terminal"], shown["speed"]) == (True, None)
        # The record stays the same. Only the progress changes.
        await save_progress(store, record.id, [], 5000)
        await seen.until(lambda: seen.downloads[record.id]["done_bytes"] == 5000)
        await store.change_state(record.id, DownloadState.PAUSED)
        await seen.until(lambda: seen.state(record.id) == "paused")


# --- large files ------------------------------------------------------------------


async def test_ten_thousand_pieces(browser: Browser, tmp_path: Path) -> None:
    store, count, size = browser.server.store, 10_000, 256 * 1024
    record = await store.add(DownloadRequest("http://a.test/x.bin", browser.folder))
    part = PartRecord(
        tmp_path / "x.part", 1, "x.bin", FileVersion(count * size, '"v"', None), size
    )
    await store.set_part(record.id, part)
    # Every second piece, so that no two neighbours look the same.
    await save_progress(store, record.id, list(range(0, count, 2)), 1000)
    await store.change_state(record.id, DownloadState.PAUSED)
    async with browser.live() as page:
        seen = Dashboard(page)
        await seen.read()
        shown = seen.downloads[record.id]["map"]
        assert len(shown) == count
        assert [look[0] for look in shown] == [3, 0] * (count // 2)


def test_changed_runs() -> None:
    waiting, done = ShownPiece(ShownState.WAITING), ShownPiece(ShownState.DONE, 1)
    other = ShownPiece(ShownState.DONE, 2)
    old = [waiting] * 6
    assert changed_runs(old, list(old)) == []
    assert changed_runs(old, [waiting, done, done, other, waiting, done]) == [
        (1, 2, 3, 1),
        (3, 1, 3, 2),
        (5, 1, 3, 1),
    ]
    # Another number of pieces is another file.
    assert changed_runs(old, [waiting] * 2) == [(0, 2, 0, None)]
    assert changed_runs([], []) == []


# --- slow browsers ----------------------------------------------------------------


def only_page(browser: Browser) -> updates._Page:
    (page,) = browser.server.updates._pages
    return page


async def test_full_queue_leads_to_a_new_snapshot(browser: Browser) -> None:
    async with browser.live() as page:
        seen = Dashboard(page)
        await seen.read()
        waiting = only_page(browser)
        # In one go, so that the sender has no chance to empty it.
        for _ in range(updates._LONGEST_QUEUE + 1):
            waiting.put("lost")
        assert waiting.queue.empty()
        async with asyncio.timeout(3):
            while (await page.receive_json())["type"] != "snapshot":
                pass


async def test_browser_that_takes_nothing_is_cut_off(
    browser: Browser, files: HeldFiles, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(updates, "_SECONDS_TO_TAKE", 0.5)
    async with browser.live() as stuck:
        await stuck.receive_json()
        # It stays connected but reads nothing more, like a frozen browser.
        assert stuck._response.connection is not None
        transport = stuck._response.connection.transport
        assert isinstance(transport, asyncio.Transport)
        transport.pause_reading()
        # More than all the buffers between the two can hold.
        only_page(browser).put('"' + "x" * 40_000_000 + '"')
        async with browser.live() as page:
            seen = Dashboard(page)
            await seen.read()
            number = (await browser.add())["id"]
            # The other page and the download do not wait for it.
            files.go.set()
            await seen.until(lambda: number in seen.gone)
            async with asyncio.timeout(3):
                while len(browser.server.updates._pages) > 1:  # noqa: ASYNC110
                    await asyncio.sleep(0.02)
        # Now it can notice that it was cut off.
        transport.resume_reading()


async def test_page_that_talks_too_much_is_closed(browser: Browser) -> None:
    async with browser.live() as page:
        await page.receive_json()
        # A short text is ignored.
        await page.send_str("hello")
        await page.send_str("x" * 5000)
        async with asyncio.timeout(3):
            while (message := await page.receive()).type is aiohttp.WSMsgType.TEXT:
                pass
        assert message.data == WSCloseCode.MESSAGE_TOO_BIG


# --- who may listen ---------------------------------------------------------------


@pytest.mark.parametrize("origin", ["", "http://evil.example", "http://127.0.0.1"])
async def test_other_sites_cannot_listen(browser: Browser, origin: str) -> None:
    with pytest.raises(WSServerHandshakeError) as error:
        async with browser.live(origin):
            pass
    assert error.value.status == 403


async def test_strangers_cannot_listen(tmp_path: Path, files: HeldFiles) -> None:
    async with browsing(tmp_path, files, logged_in=False) as stranger:
        with pytest.raises(WSServerHandshakeError) as error:
            async with stranger.live():
                pass
        assert error.value.status == 401


async def test_normal_request_is_refused(browser: Browser) -> None:
    error = await browser.ask("GET", "/api/live", status=400)
    assert error["code"] == "refused"


# --- stopping ---------------------------------------------------------------------


async def test_page_sees_the_pause_when_the_server_stops(browser: Browser) -> None:
    async with browser.live() as page:
        seen = Dashboard(page)
        number = (await browser.add())["id"]
        await seen.until(lambda: seen.state(number) == "downloading")
        # What open_server() does at its end, before it stops answering.
        await browser.server.manager.stop()
        async with asyncio.TaskGroup() as group:
            group.create_task(browser.server.updates.finish())
            await seen.until(lambda: seen.state(number) == "paused")
            async with asyncio.timeout(3):
                while (message := await page.receive()).type is aiohttp.WSMsgType.TEXT:
                    pass
            assert message.data == WSCloseCode.GOING_AWAY
    one = f"/api/downloads/{number}"
    error = await browser.ask("POST", f"{one}/resume", status=503)
    assert error["code"] == "stopping"
    # One that comes too late is closed at once.
    async with browser.live() as late:
        assert (await late.receive(timeout=3)).data == WSCloseCode.GOING_AWAY
