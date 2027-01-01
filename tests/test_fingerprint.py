"""Every finished file is read once: its SHA-256, the result and the other downloads."""

import asyncio
import hashlib
import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from aiohttp import web
from api_fakes import Dashboard, browsing
from engine_fakes import KB, FileServer, bench, random_file

from downloader.engine.states import DownloadState
from downloader.store.models import ChecksumResult

WRONG = "0" * 128


class HeldReading:
    """Stops the first thread that reads a finished file, until `go` is set."""

    def __init__(self) -> None:
        self.go = threading.Event()
        self.thread: int | None = None
        self.priority: int | None = None
        self._real = os.pread

    def __call__(self, descriptor: int, size: int, offset: int) -> bytes:
        if self.thread is None:
            self.thread = threading.get_native_id()
            self.priority = os.getpriority(os.PRIO_PROCESS, self.thread)
            assert self.go.wait(10)
        return self._real(descriptor, size, offset)

    async def until_reading(self) -> None:
        async with asyncio.timeout(10):
            while self.thread is None:  # noqa: ASYNC110
                await asyncio.sleep(0.01)


@contextmanager
def holding(monkeypatch: pytest.MonkeyPatch) -> Iterator[HeldReading]:
    held = HeldReading()
    with monkeypatch.context() as patch:
        patch.setattr(os, "pread", held)
        try:
            yield held
        finally:
            held.go.set()


@pytest.mark.parametrize("algorithm", [None, "sha256", "sha512", "sha1", "md5"])
async def test_fingerprint_of_a_good_file(
    tmp_path: Path, algorithm: str | None
) -> None:
    files = FileServer(random_file(600 * KB))
    given = (
        algorithm and f"{algorithm}:{hashlib.new(algorithm, files.data).hexdigest()}"
    )
    async with browsing(tmp_path, files) as browser:
        added = await browser.add(checksum=given)
        ends = ("sha256", "checksum_result", "completed_at")
        assert [added[name] for name in ends] == [None] * 3
        done = await browser.until_state(added["id"], "completed")
        # Always the SHA-256, whatever was compared.
        assert done["sha256"] == hashlib.sha256(files.data).hexdigest()
        assert done["checksum_result"] == ("matches" if given else "not_given")
        assert done["completed_at"] >= done["created_at"]
        # The history can show the same.
        (old,) = (await browser.ask("GET", "/api/history"))["downloads"]
        assert [old[name] for name in ends] == [done[name] for name in ends]


async def test_wrong_file_gets_no_fingerprint(tmp_path: Path) -> None:
    files = FileServer(random_file(600 * KB))
    async with browsing(tmp_path, files) as browser:
        number = (await browser.add(checksum=f"sha512:{WRONG}"))["id"]
        one = f"/api/downloads/{number}"
        failed = await browser.until_state(number, "failed")
        assert failed["checksum_result"] == "wrong"
        assert failed["error"]["code"] == "wrong_checksum"
        assert failed["sha256"] is failed["completed_at"] is None
        # A new try begins without the old result.
        again = await browser.ask("POST", f"{one}/retry", {"restart": True})
        assert again["checksum_result"] is None
        await browser.until_state(number, "failed")
        cancelled = (await browser.ask("POST", f"{one}/cancel"))["download"]
        assert cancelled["checksum_result"] is cancelled["completed_at"] is None


async def test_page_sees_the_reading_but_not_the_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = FileServer(random_file(600 * KB))
    async with browsing(tmp_path, files) as browser, browser.live() as page:
        seen = Dashboard(page)
        with holding(monkeypatch):
            number = (await browser.add())["id"]
            await seen.until(lambda: seen.state(number) == "verifying")
            await seen.until(
                lambda: seen.downloads[number]["verified_bytes"] is not None
            )
            shown = seen.downloads[number]
            assert shown["checksum"] is shown["sha256"] is None
            assert shown["checksum_result"] is None
            assert shown["done_bytes"] == len(files.data)
        await seen.until(lambda: number in seen.gone)
        last = seen.gone[number]
        assert last is not None
        assert last["sha256"] == hashlib.sha256(files.data).hexdigest()
        assert last["verified_bytes"] is None


async def test_reading_does_not_hold_up_another_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with browsing(tmp_path, FileServer(random_file(600 * KB))) as browser:
        with holding(monkeypatch) as held:
            first = (await browser.add("a.bin"))["id"]
            await held.until_reading()
            # Not the main thread, and every other thread goes first.
            assert held.thread != threading.get_native_id()
            assert held.priority is not None
            assert held.priority > os.getpriority(os.PRIO_PROCESS, 0)
            second = (await browser.add("b.bin"))["id"]
            # From its first byte to its own fingerprint, while the first one is stuck.
            await browser.until_state(second, "completed")
            found = await browser.ask("GET", f"/api/downloads/{first}")
            assert found["state"] == "verifying"
        await browser.until_state(first, "completed")


@pytest.mark.parametrize("ranges", [True, False])
async def test_reading_can_be_paused_and_continued(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ranges: bool
) -> None:
    """Also if the server cannot send parts: nothing has to be downloaded again."""
    server = FileServer(random_file(600 * KB))
    if not ranges:

        async def whole(_: web.Request, __: int) -> web.Response:
            return web.Response(body=server.data, headers=server.headers())

        server.trick = whole
    async with bench(server, tmp_path) as item:
        with holding(monkeypatch) as held:
            download = await item.again()
            running = asyncio.create_task(download.run())
            await held.until_reading()
            assert (await item.record()).state is DownloadState.VERIFYING
            download.pause()
            await asyncio.sleep(0.05)
            # It waits for the running step, so that no thread reads a closed file.
            assert not running.done()
            held.go.set()
            await asyncio.wait({running})
            assert running.cancelled()
        paused = await item.record()
        assert (paused.state, paused.sha256) == (DownloadState.PAUSED, None)
        assert os.listdir(tmp_path) == ["file.bin.part"]
        server.requests.clear()
        result = await (await item.again()).run()
        record = await item.record()
    assert server.requests == []
    assert result.path.read_bytes() == server.data
    assert record.sha256 == hashlib.sha256(server.data).hexdigest()
    assert record.checksum_result is ChecksumResult.NOT_GIVEN
