"""Several downloads in one program: the queue, the actions and stopping."""

import asyncio
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import pytest
from aiohttp import web
from engine_fakes import QUICK, FileServer, is_check, random_file
from link_fakes import networks, serve

from downloader.engine.actions import open_store
from downloader.engine.local import LocalSystem
from downloader.engine.local_linux import linux_system
from downloader.engine.manager import DownloadManager, DownloadView, open_manager
from downloader.engine.models import DownloadError, DownloadRequest, ErrorCode
from downloader.engine.pieces import PieceMap, ShownState
from downloader.engine.resume import ResumeOptions
from downloader.engine.states import DownloadState
from downloader.store.settings import Settings

S = DownloadState


class Gate(FileServer):
    """Sends the data of a path only after the test opens it."""

    def __init__(self) -> None:
        super().__init__(random_file(600_000), self._wait)
        self.open: set[str] = set()
        self.changed = asyncio.Event()

    async def _wait(self, request: web.Request, _: int) -> None:
        while not is_check(request) and request.path not in self.open:
            await self.changed.wait()

    def let_through(self, *paths: str) -> None:
        self.open.update(paths)
        self.changed.set()
        self.changed = asyncio.Event()


@dataclass
class Desk:
    manager: DownloadManager
    server: Gate
    base: str
    folder: Path

    async def add(self, name: str) -> int:
        request = DownloadRequest(f"{self.base}/{name}?token=hidden", self.folder)
        return (await self.manager.create(request)).record.id

    async def states(self) -> list[DownloadState]:
        views = await self.manager.active() + await self.manager.history()
        views.sort(key=lambda view: view.record.id)
        return [view.record.state for view in views]

    async def until(
        self, number: int, check: Callable[[DownloadView], bool]
    ) -> DownloadView:
        async with asyncio.timeout(10):
            while not check(view := await self.manager.view(number)):  # noqa: ASYNC110
                await asyncio.sleep(0.01)
        return view

    async def until_state(self, number: int, state: DownloadState) -> DownloadView:
        return await self.until(number, lambda view: view.record.state is state)

    async def until_saved(self, number: int) -> DownloadView:
        return await self.until(number, lambda view: view.progress.done_bytes > 0)


@pytest.fixture
def local(tmp_path: Path) -> LocalSystem:
    return linux_system(tmp_path / "state")


@pytest.fixture
async def server() -> Gate:
    return Gate()


@asynccontextmanager
async def desk_of(
    local: LocalSystem, server: Gate, tmp_path: Path
) -> AsyncIterator[Desk]:
    folder = tmp_path / "files"
    folder.mkdir(exist_ok=True)
    async with (
        serve(server.handle) as base,
        open_store(local) as store,
        open_manager(networks(2), local, store, limits=QUICK) as manager,
    ):
        yield Desk(manager, server, base, folder)


@pytest.fixture
async def desk(local: LocalSystem, server: Gate, tmp_path: Path) -> AsyncIterator[Desk]:
    async with desk_of(local, server, tmp_path) as desk:
        yield desk


async def refused(work: Awaitable[object], code: ErrorCode) -> None:
    with pytest.raises(DownloadError) as error:
        await work
    assert error.value.code is code
    assert "splice" not in str(error.value)


# --- the queue --------------------------------------------------------------------


async def test_fourth_download_waits_and_starts_by_itself(desk: Desk) -> None:
    first, second, third, fourth, fifth = [
        await desk.add(name) for name in ("a", "b", "c", "d", "e")
    ]
    for number in (first, second, third):
        await desk.until_state(number, S.DOWNLOADING)
    assert (await desk.states())[3:] == [S.QUEUED, S.QUEUED]
    assert {path for _, path, _ in desk.server.requests} == {"/a", "/b", "/c"}

    desk.server.let_through("/b")
    await desk.until_state(second, S.COMPLETED)
    # The one that waited longest is next, and only that one.
    await desk.until_state(fourth, S.DOWNLOADING)
    assert (await desk.manager.view(fifth)).record.state is S.QUEUED
    desk.server.let_through("/a", "/c", "/d", "/e")
    for number in (first, third, fourth, fifth):
        await desk.until_state(number, S.COMPLETED)
    saved = sorted(os.listdir(desk.folder))
    assert saved == ["a", "b", "c", "d", "e"]
    assert all((desk.folder / n).read_bytes() == desk.server.data for n in saved)


async def test_number_of_places_is_a_setting(
    local: LocalSystem, server: Gate, tmp_path: Path
) -> None:
    async with desk_of(local, server, tmp_path) as desk:
        await desk.manager.change_settings(Settings(tmp_path, max_running=1))
        first, second = await desk.add("a"), await desk.add("b")
        await desk.until_state(first, S.DOWNLOADING)
        assert (await desk.states())[1] is S.QUEUED
        await desk.manager.change_settings(Settings(tmp_path, max_running=2))
        await desk.until_state(second, S.DOWNLOADING)
        # Fewer places stop nothing.
        await desk.manager.change_settings(Settings(tmp_path, max_running=1))
        assert await desk.states() == [S.DOWNLOADING] * 2
        third = await desk.add("c")
    async with desk_of(local, server, tmp_path) as desk:
        # It is remembered. The queued one starts, the two others stay paused.
        await desk.until_state(third, S.FAILED)  # its server is gone
        assert await desk.states() == [S.PAUSED, S.PAUSED, S.FAILED]


async def test_pausing_makes_room(desk: Desk) -> None:
    numbers = [await desk.add(name) for name in ("a", "b", "c", "d")]
    for number in numbers[:3]:
        await desk.until_state(number, S.DOWNLOADING)
    assert (await desk.manager.pause(numbers[0])).record.state is S.PAUSED
    await desk.until_state(numbers[3], S.DOWNLOADING)
    # It has to wait now, at the end of the queue.
    assert (await desk.manager.resume(numbers[0])).record.state is S.QUEUED
    await refused(desk.manager.resume(numbers[0]), ErrorCode.ALREADY_RUNNING)
    desk.server.let_through("/b", "/a")
    await desk.until_state(numbers[0], S.COMPLETED)


async def test_waiting_download_can_be_paused_and_cancelled(desk: Desk) -> None:
    numbers = [await desk.add(name) for name in ("a", "b", "c", "d", "e")]
    assert (await desk.manager.pause(numbers[3])).record.state is S.PAUSED
    view, kept = await desk.manager.cancel(numbers[4])
    assert (view.record.state, kept) == (S.CANCELLED, None)
    desk.server.let_through("/a", "/b", "/c", "/d", "/e")
    for number in numbers[:3]:
        await desk.until_state(number, S.COMPLETED)
    assert (await desk.states())[3:] == [S.PAUSED, S.CANCELLED]


async def test_failed_download_does_not_end_the_others(desk: Desk) -> None:
    async def trick(request: web.Request, network: int) -> web.StreamResponse | None:
        if request.path == "/gone":
            return web.Response(status=404)
        await Gate._wait(desk.server, request, network)
        return None

    desk.server.trick = trick
    good, gone = await desk.add("a"), await desk.add("gone")
    record = (await desk.until_state(gone, S.FAILED)).record
    assert record.error_code is ErrorCode.LINK_REFUSED
    assert "the file is not there" in (record.error or "")
    desk.server.let_through("/a")
    await desk.until_state(good, S.COMPLETED)


# --- actions ----------------------------------------------------------------------


async def test_pause_at_once_and_twice(desk: Desk) -> None:
    number = await desk.add("a")
    # Its task has not run yet, so it is not even checking.
    for _ in range(2):
        assert (await desk.manager.pause(number)).record.state is S.PAUSED


async def test_pause_saves_and_resume_continues(desk: Desk) -> None:
    desk.server.pause = {0: 0.01, 1: 0.01}
    desk.server.let_through("/a")
    number = await desk.add("a")
    before = await desk.until_saved(number)
    assert before.progress.total_bytes == len(desk.server.data)
    paused = await desk.manager.pause(number)
    assert paused.progress.done_bytes >= before.progress.done_bytes
    assert {item.name for item in paused.progress.networks} == {"net0", "net1"}
    found = (await desk.manager.piece_map(number)).pieces
    done = [piece for piece in found if piece.state is ShownState.DONE]
    assert done
    assert all(piece.network for piece in done)
    desk.server.pause = {}
    await desk.manager.resume(number)
    view = await desk.until_state(number, S.COMPLETED)
    assert view.progress.done_bytes == len(desk.server.data)
    assert any("Continuing" in text for text in view.messages)
    assert (desk.folder / "a").read_bytes() == desk.server.data


async def test_cancel_deletes_the_part_file_of_a_running_download(desk: Desk) -> None:
    number = await desk.add("a")
    await desk.until_state(number, S.DOWNLOADING)
    async with asyncio.timeout(5):
        while not list(desk.folder.iterdir()):  # noqa: ASYNC110
            await asyncio.sleep(0.01)
    view, kept = await desk.manager.cancel(number)
    assert (view.record.state, kept) == (S.CANCELLED, None)
    assert list(desk.folder.iterdir()) == []
    await refused(desk.manager.cancel(number), ErrorCode.ALREADY_CANCELLED)
    await refused(desk.manager.resume(number), ErrorCode.USE_RETRY)
    desk.server.let_through("/a")
    await desk.manager.retry(number)
    await desk.until_state(number, S.COMPLETED)
    await refused(desk.manager.cancel(number), ErrorCode.ALREADY_COMPLETE)
    await refused(desk.manager.pause(number), ErrorCode.ALREADY_COMPLETE)


async def test_cancel_keeps_a_file_that_may_be_another(desk: Desk) -> None:
    desk.server.pause = {0: 0.01, 1: 0.01}
    desk.server.let_through("/a")
    number = await desk.add("a")
    await desk.until_saved(number)
    await desk.manager.pause(number)
    part = desk.folder / "a.part"
    (desk.folder / "other").write_text("mine")
    (desk.folder / "other").rename(part)
    _, kept = await desk.manager.cancel(number)
    assert kept == part
    assert part.read_text() == "mine"


async def test_refused_resume_has_a_code_and_can_restart(desk: Desk) -> None:
    desk.server.pause = {0: 0.01, 1: 0.01}
    desk.server.let_through("/a")
    number = await desk.add("a")
    await desk.until_saved(number)
    await desk.manager.pause(number)
    (desk.folder / "a.part").unlink()
    await desk.manager.resume(number)
    view = await desk.until(number, lambda view: view.record.error is not None)
    assert view.record.state is S.PAUSED
    assert view.record.error_code is ErrorCode.CANNOT_CONTINUE
    await desk.manager.resume(number, ResumeOptions(restart=True))
    await desk.until_state(number, S.COMPLETED)
    assert (desk.folder / "a").read_bytes() == desk.server.data


async def test_new_link(desk: Desk) -> None:
    desk.server.pause = {0: 0.01, 1: 0.01}
    desk.server.let_through("/a", "/new")
    number = await desk.add("a")
    await desk.until_saved(number)
    link = f"{desk.base}/new"
    await refused(desk.manager.replace_link(number, link), ErrorCode.MUST_PAUSE)
    await desk.manager.pause(number)
    view = await desk.manager.replace_link(number, link)
    assert view.record.request.url == link
    assert view.record.state is S.PAUSED
    desk.server.etag = '"other"'
    await refused(desk.manager.replace_link(number, link), ErrorCode.NEW_LINK_REFUSED)


async def test_removing(desk: Desk) -> None:
    desk.server.let_through("/a", "/b")
    done, also_done, running = [await desk.add(name) for name in ("a", "b", "c")]
    await desk.until_state(done, S.COMPLETED)
    await desk.until_state(also_done, S.COMPLETED)
    await desk.until(running, lambda view: view.record.part is not None)
    await refused(desk.manager.remove(running), ErrorCode.MUST_PAUSE)
    await desk.manager.pause(running)
    await refused(desk.manager.remove(running), ErrorCode.MUST_CANCEL)
    await desk.manager.remove(done)
    await refused(desk.manager.view(done), ErrorCode.NOT_FOUND)
    assert await desk.manager.remove_finished() == 1
    assert [view.record.id for view in await desk.manager.active()] == [running]
    assert await desk.manager.history() == []
    assert sorted(os.listdir(desk.folder)) == ["a", "b", "c.part"]


async def test_unknown_download(desk: Desk) -> None:
    manager = desk.manager
    for work in (
        manager.view(9), manager.piece_map(9), manager.pause(9), manager.resume(9),
        manager.cancel(9), manager.remove(9), manager.replace_link(9, "http://a/b"),
    ):  # fmt: skip
        await refused(work, ErrorCode.NOT_FOUND)


async def test_download_of_a_terminal_is_left_alone(
    desk: Desk, local: LocalSystem
) -> None:
    async with open_store(local) as store:
        number = (await store.add(DownloadRequest(f"{desk.base}/a", desk.folder))).id
        lock = await asyncio.to_thread(local.locks.try_lock, number)
        assert lock is not None
        await store.change_state(number, S.CHECKING)
    try:
        # It is shown, but only the terminal can change it.
        assert (await desk.manager.view(number)).record.state is S.CHECKING
        for work in (desk.manager.pause(number), desk.manager.cancel(number)):
            await refused(work, ErrorCode.IN_USE)
    finally:
        await asyncio.to_thread(lock.release)
    assert desk.server.requests == []


# --- unknown size -----------------------------------------------------------------


async def test_unknown_size_is_none_and_not_zero(desk: Desk) -> None:
    more = asyncio.Event()

    async def trick(request: web.Request, _: int) -> web.StreamResponse:
        response = web.StreamResponse()
        response.enable_chunked_encoding()
        await response.prepare(request)
        await response.write(bytes(2_000_000))
        if not is_check(request):
            await more.wait()
        return response

    desk.server.trick = trick
    number = await desk.add("a")
    view = await desk.until(number, lambda view: view.progress.done_bytes > 0)
    assert view.progress.total_bytes is None
    assert await desk.manager.piece_map(number) == PieceMap()
    assert (await desk.manager.pause(number)).progress.total_bytes is None
    more.set()
    await desk.manager.resume(number, ResumeOptions(restart=True))
    view = await desk.until_state(number, S.COMPLETED)
    # Now that the file is complete, its size is known.
    assert view.progress.total_bytes == view.progress.done_bytes == 2_000_000


# --- stopping ---------------------------------------------------------------------


async def test_stopping_saves_everything_and_keeps_the_queue(
    local: LocalSystem, server: Gate, tmp_path: Path
) -> None:
    server.pause = {0: 0.01, 1: 0.01}
    server.let_through("/a")
    async with desk_of(local, server, tmp_path) as desk:
        numbers = [await desk.add(name) for name in ("a", "b", "c", "d")]
        saved = (await desk.until_saved(numbers[0])).progress.done_bytes
    async with open_store(local) as store:
        states = [record.state for record in await store.list_all()]
        assert states == [S.PAUSED, S.PAUSED, S.PAUSED, S.QUEUED]
        assert (await store.saved_bytes())[numbers[0]] >= saved
        colours = await store.completed_pieces(numbers[0])
    # After a restart, the piece map still has its colours.
    async with desk_of(local, server, tmp_path) as desk:
        shown = (await desk.manager.piece_map(numbers[0])).pieces
        assert colours
        assert {
            index: piece.network
            for index, piece in enumerate(shown)
            if piece.state is ShownState.DONE
        } == colours


async def test_nothing_new_starts_while_stopping(desk: Desk) -> None:
    number = await desk.add("a")
    await desk.until_state(number, S.DOWNLOADING)
    await desk.manager.stop()
    assert (await desk.manager.view(number)).record.state is S.PAUSED
    await refused(desk.manager.resume(number), ErrorCode.STOPPING)
    request = DownloadRequest(f"{desk.base}/b", desk.folder)
    await refused(desk.manager.create(request), ErrorCode.STOPPING)
    assert await desk.states() == [S.PAUSED]


async def test_messages_hold_no_token(desk: Desk) -> None:
    desk.server.trick = lambda *_: asyncio.sleep(0, web.Response(status=403))
    view = await desk.until_state(await desk.add("a"), S.FAILED)
    assert view.messages
    assert "hidden" not in "".join([*view.messages, view.record.error or ""])
