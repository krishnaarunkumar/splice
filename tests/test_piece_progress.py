"""Progress inside a piece, as a page sees it: real bytes, and never full too early."""

import threading
from pathlib import Path

import pytest
from api_fakes import ALMOST_FULL, Browser, Dashboard, browsing
from engine_fakes import KB, FileServer, random_file
from link_fakes import networks

from downloader.api import updates
from downloader.engine.local_linux import LinuxDisk

PIECE = 256 * KB


@pytest.fixture(autouse=True)
def quick_looks(monkeypatch: pytest.MonkeyPatch) -> None:
    """More looks than four times a second, so that the tests can be short."""
    monkeypatch.setattr(updates, "_LOOK_SECONDS", 0.03)


async def begin(browser: Browser, seen: Dashboard) -> int:
    number: int = (await browser.add(connections=1))["id"]
    await seen.until(lambda: seen.downloads.get(number, {}).get("piece_count"))
    return number


async def test_pane_of_a_slow_network_fills_gradually(tmp_path: Path) -> None:
    # 16 KB every 30 ms, so a piece takes about half a second.
    files = FileServer(random_file(600 * KB), pause={0: 0.03})
    async with (
        browsing(tmp_path, files, networks(1)) as browser,
        browser.live() as page,
    ):
        seen = Dashboard(page)
        number = await begin(browser, seen)
        assert seen.downloads[number]["piece_size"] == PIECE
        levels = [seen.level(number, range(1))]
        whole_file = [seen.level(number, range(3))]
        while seen.downloads[number]["map"][0][0] != 3:
            await seen.read()
            levels.append(seen.level(number, range(1)))
            whole_file.append(seen.level(number, range(3)))
            # Full and safe on the disk are the same moment.
            is_saved = seen.downloads[number]["map"][0][0] == 3
            assert (levels[-1] == 1) is is_saved
            assert (seen.downloads[number]["done_bytes"] >= PIECE) is is_saved
        # It only rises, in many small steps and not in one jump.
        assert levels == sorted(levels)
        assert whole_file == sorted(whole_file)
        between = {level for level in levels if 0 < level < ALMOST_FULL}
        assert len(between) >= 5
        assert max(between) - min(between) > 0.4
        # A pane for all three pieces has only the share of the first one.
        assert 0.3 < whole_file[-1] < 0.6
        await seen.until(lambda: number in seen.gone)
        last = seen.gone[number]
        assert last is not None
        assert last["fetching"] == []


async def test_received_piece_is_not_full_before_it_is_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    disk_is_ready = threading.Event()
    real = LinuxDisk.sync_data

    def slow_sync(self: LinuxDisk, descriptor: int) -> None:
        assert disk_is_ready.wait(10)
        real(self, descriptor)

    monkeypatch.setattr(LinuxDisk, "sync_data", slow_sync)
    files = FileServer(random_file(200 * KB))
    async with (
        browsing(tmp_path, files, networks(1)) as browser,
        browser.live() as page,
    ):
        seen = Dashboard(page)
        try:
            number = await begin(browser, seen)
            await seen.until(lambda: seen.downloads[number]["map"][0][0] == 2)
            shown = seen.downloads[number]
            # Every byte arrived, but a power cut would still lose them.
            assert (shown["fetching"], shown["done_bytes"]) == ([], 0)
            assert seen.level(number, range(1)) == ALMOST_FULL
        finally:
            disk_is_ready.set()
        await seen.until(lambda: number in seen.gone)
        last = seen.gone[number]
        assert last is not None
        assert last["map"][0][0] == 3


async def test_both_networks_of_a_race_are_sent(tmp_path: Path) -> None:
    files = FileServer(random_file(600 * KB), pause={0: 0.06, 1: 0.01})
    async with browsing(tmp_path, files) as browser, browser.live() as page:
        seen = Dashboard(page)
        number = await begin(browser, seen)

        def racing() -> dict[int, int]:
            found = seen.downloads[number]["fetching"]
            both = {network: count for _, network, count in found}
            return (
                both if len(both) == 2 and len({item[0] for item in found}) == 1 else {}
            )

        await seen.until(lambda: min(racing().values(), default=0) > 0)
        ((piece, *_), _) = seen.downloads[number]["fetching"]
        # The pane follows the one that is ahead. The two are never added up.
        level = seen.level(number, range(piece, piece + 1))
        size = min(PIECE, 600 * KB - piece * PIECE)
        assert level == min(max(racing().values()) / size, ALMOST_FULL)
        await seen.until(lambda: number in seen.gone)


async def test_paused_download_has_no_progress_inside_pieces(tmp_path: Path) -> None:
    files = FileServer(random_file(600 * KB), pause={0: 0.03})
    async with (
        browsing(tmp_path, files, networks(1)) as browser,
        browser.live() as page,
    ):
        seen = Dashboard(page)
        number = await begin(browser, seen)
        await seen.until(lambda: any(i[2] for i in seen.downloads[number]["fetching"]))
        one = f"/api/downloads/{number}"
        found = await browser.ask("GET", one)
        assert found["fetching"][0][0] == 0
        await browser.ask("POST", f"{one}/pause")
        await seen.until(lambda: seen.state(number) == "paused")
        assert seen.downloads[number]["fetching"] == []
        # Unfinished pieces are fetched again from their start.
        assert seen.level(number, range(1)) == 0
