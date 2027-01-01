"""Continue a download after a pause or a kill, but only if that is safe."""

import asyncio
import hashlib
import os
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from aiohttp import web
from engine_fakes import (
    Bench,
    FileServer,
    bench,
    check_saved,
    downloading,
    is_check,
    random_file,
    saved_state,
)
from fakes import FakeNetworks
from link_fakes import networks

from downloader.engine import downloader
from downloader.engine.actions import cancel
from downloader.engine.downloader import Download, LinkRefusedError
from downloader.engine.local_linux import LinuxDisk
from downloader.engine.models import Checksum, DownloadError, FileVersion
from downloader.engine.resume import (
    Match,
    ResumeOptions,
    ResumeRefusedError,
    compare,
)
from downloader.engine.states import DownloadState
from downloader.netif.models import NetworkInterface
from downloader.store.downloads import DownloadStore
from downloader.store.models import ChecksumResult

SAME_FILE = ResumeOptions(same_file=True)
RESTART = ResumeOptions(restart=True)
DATE = "Mon, 28 Dec 2026 10:00:00 GMT"


def slow_server() -> FileServer:
    return FileServer(random_file(), pause={0: 0.003, 1: 0.003})


def sum_of(server: FileServer) -> Checksum:
    return Checksum("sha256", hashlib.sha256(server.data).hexdigest())


async def refused(
    item: Bench, match: str, options: ResumeOptions | None = None
) -> None:
    """It says why, keeps everything, and can be tried again."""
    before = await item.record()
    pieces = await item.store.completed_pieces(item.number)
    with pytest.raises(ResumeRefusedError, match=match) as error:
        await (await item.again(options)).run()
    assert "Nothing was deleted" in str(error.value)
    assert "splice" not in str(error.value)
    after = await item.record()
    assert (after.state, after.error) == (DownloadState.PAUSED, str(error.value))
    assert after.part == before.part
    assert await item.store.completed_pieces(item.number) == pieces


def replace_with_copy(part: Path) -> None:
    """The same bytes and the same name, but another file."""
    copy = part.with_name("copy")
    copy.write_bytes(part.read_bytes())
    copy.rename(part)


async def until_state(item: Bench, state: DownloadState) -> None:
    async with asyncio.timeout(10):
        while (await item.record()).state is not state:  # noqa: ASYNC110
            await asyncio.sleep(0.005)


async def test_only_missing_pieces_are_fetched(tmp_path: Path) -> None:
    server = slow_server()
    async with bench(server, tmp_path) as item:
        await item.pause_early()
        saved = await saved_state(tmp_path)
        saved.check_pieces(server.data)
        part = saved.record.part
        assert part is not None
        assert part.piece_size is not None
        # A power cut may leave anything in places that were never recorded.
        damaged = bytearray(b"\xff" * len(server.data))
        for index in saved.pieces:
            place = slice(index * part.piece_size, (index + 1) * part.piece_size)
            damaged[place] = server.data[place]
        with part.path.open("r+b") as file:
            file.write(damaged)

        server.requests.clear()
        # Another number of networks must not change the size of the pieces.
        item.platform = networks(1)
        download = await item.again()
        result = await download.run()
        progress = download.progress()
    check_saved(result, server)
    asked = {w.partition("-")[0] for _, _, w in server.requests if w != "bytes=0-0"}
    assert asked
    for index in saved.pieces:
        assert f"bytes={index * part.piece_size}" not in asked
    assert result.earlier_bytes == len(saved.pieces) * part.piece_size
    # The network of the first run is still listed, with what it did.
    assert sum(network.saved_bytes for network in progress.networks) == result.size
    after = await saved_state(tmp_path)
    assert after.total("saved_bytes") == result.size
    assert after.total("bytes_used") == result.bytes_used
    assert result.bytes_used >= result.size
    assert any("are already there" in text for text in item.told)


def used_by(download: Download) -> int:
    return sum(item.bytes_used for item in download.progress().networks)


async def test_many_pauses_count_every_byte_once(tmp_path: Path) -> None:
    server = FileServer(random_file(), pause={0: 0.02, 1: 0.02})
    used = 0
    async with bench(server, tmp_path) as item:
        for _ in range(3):
            download = await item.again()
            running = asyncio.create_task(download.run())
            async with asyncio.timeout(10):
                while used_by(download) < used + 100_000:  # noqa: ASYNC110
                    await asyncio.sleep(0.005)
            download.pause()
            await asyncio.wait({running})
            assert running.cancelled()
            now = (await saved_state(tmp_path)).total("bytes_used")
            assert now == used_by(download)
            assert now > used
            used = now
        check_saved(await (await item.again()).run(), server)
    assert (await saved_state(tmp_path)).total("saved_bytes") == len(server.data)


def shorten_file(part: Path) -> None:
    os.truncate(part, 1000)


def lengthen_file(part: Path) -> None:
    os.truncate(part, part.stat().st_size + 1)


@pytest.mark.parametrize("same_file", [False, True])
@pytest.mark.parametrize(
    ("damage", "reason"),
    [
        (Path.unlink, "is not there"),
        (shorten_file, "changed the size"),
        (lengthen_file, "changed the size"),
    ],
)
async def test_wrong_part_file_is_refused(
    tmp_path: Path, damage: Callable[[Path], None], reason: str, same_file: bool
) -> None:
    server = slow_server()
    async with bench(server, tmp_path) as item:
        await item.pause_early()
        damage(tmp_path / "file.bin.part")
        server.requests.clear()
        await refused(item, reason, ResumeOptions(same_file=same_file))
        # The local check comes first, so no data was used for this.
        assert server.requests == []


async def test_replaced_file_needs_the_users_word(tmp_path: Path) -> None:
    server = slow_server()
    async with bench(server, tmp_path) as item:
        await item.pause_early()
        replace_with_copy(tmp_path / "file.bin.part")
        await refused(item, "may still be good")
        download = await item.again(SAME_FILE)
        check_saved(await download.run(), server)
    assert any("cannot verify" in text for text in item.told)


async def test_same_file_is_remembered_only_if_it_was_accepted(tmp_path: Path) -> None:
    server = slow_server()
    async with bench(server, tmp_path) as item:
        await item.pause_early()
        replace_with_copy(tmp_path / "file.bin.part")
        server.etag = '"v2"'
        await refused(item, "ETag is different", SAME_FILE)
        await refused(item, "inode")
        server.etag = '"v1"'
        download = await item.again(SAME_FILE)
        running = asyncio.create_task(download.run())
        await until_state(item, DownloadState.DOWNLOADING)
        await asyncio.sleep(0.1)
        download.pause()
        await asyncio.wait({running})
        # Confirmed once, so the next time needs no option.
        check_saved(await (await item.again()).run(), server)


async def test_same_file_with_a_checksum_gives_no_warning(tmp_path: Path) -> None:
    server = slow_server()
    async with bench(server, tmp_path, checksum=sum_of(server)) as item:
        await item.pause_early()
        replace_with_copy(tmp_path / "file.bin.part")
        check_saved(await (await item.again(SAME_FILE)).run(), server)
    assert not any("cannot verify" in text for text in item.told)


async def test_same_file_needs_more_than_the_size(tmp_path: Path) -> None:
    server = slow_server()
    server.etag = None
    async with bench(server, tmp_path, checksum=sum_of(server)) as item:
        await item.pause_early()
        await refused(item, "ETag or Last-Modified date must be the same", SAME_FILE)
        # Without the option, the checksum is enough.
        check_saved(await (await item.again()).run(), server)
    assert any("checksum will decide" in text for text in item.told)


async def test_only_the_size_is_not_enough_without_a_checksum(tmp_path: Path) -> None:
    server = slow_server()
    server.etag = None
    async with bench(server, tmp_path) as item:
        await item.pause_early()
        await refused(item, "Only the size")


async def test_date_is_enough_but_gives_a_warning(tmp_path: Path) -> None:
    server = slow_server()
    server.etag, server.last_modified = None, DATE
    async with bench(server, tmp_path) as item:
        await item.pause_early()
        server.last_modified = "Tue, 29 Dec 2026 10:00:00 GMT"
        await refused(item, "Last-Modified date is different")
        server.last_modified = DATE
        check_saved(await (await item.again()).run(), server)
    assert any("gives no ETag" in text for text in item.told)


@pytest.mark.parametrize("change", ["etag", "size"])
async def test_changed_remote_file_is_refused(tmp_path: Path, change: str) -> None:
    server = slow_server()
    async with bench(server, tmp_path) as item:
        await item.pause_early()
        if change == "etag":
            server.etag = '"v2"'
        else:
            server.data += b"more"
        await refused(item, "has changed")
        saved = await saved_state(tmp_path)
        assert saved.pieces
        assert os.listdir(tmp_path) == ["file.bin.part"]
        # What the user is offered instead.
        check_saved(await (await item.again(RESTART)).run(), server)


@pytest.mark.parametrize(
    ("saved", "found", "expected"),
    [
        ((9, "a", "x"), (9, "a", "y"), Match.ETAG),
        ((9, "a", "x"), (9, "b", "x"), Match.DIFFERENT),
        ((9, "a", "x"), (8, "a", "x"), Match.DIFFERENT),
        ((9, "a", "x"), (None, "a", "x"), Match.DIFFERENT),
        ((9, "a", "x"), (9, None, "x"), Match.DATE),
        ((9, None, "x"), (9, "a", "y"), Match.DIFFERENT),
        ((9, "a", None), (9, None, "x"), Match.SIZE_ONLY),
        ((9, None, None), (9, None, None), Match.SIZE_ONLY),
    ],
)
def test_comparing_versions(
    saved: tuple[int | None, str | None, str | None],
    found: tuple[int | None, str | None, str | None],
    expected: Match,
) -> None:
    assert compare(FileVersion(*saved), FileVersion(*found)) is expected


async def test_restart_deletes_only_after_the_link_works(tmp_path: Path) -> None:
    server = slow_server()
    broken = True

    async def trick(_: web.Request, __: int) -> web.Response | None:
        return web.Response(status=404) if broken else None

    async with bench(server, tmp_path) as item:
        await item.pause_early()
        used = (await saved_state(tmp_path)).total("bytes_used")
        server.trick = trick
        with pytest.raises(LinkRefusedError):
            await (await item.again(RESTART)).run()
        saved = await saved_state(tmp_path)
        assert saved.record.state is DownloadState.FAILED
        assert saved.pieces
        saved.check_pieces(server.data)

        broken = False
        result = await (await item.again(RESTART)).run()
    check_saved(result, server)
    assert os.listdir(tmp_path) == ["file.bin"]
    assert result.earlier_bytes == 0
    after = await saved_state(tmp_path)
    assert after.total("saved_bytes") == len(server.data)
    # The data of the first try was used, so it stays counted.
    assert after.total("bytes_used") >= used + len(server.data)
    assert after.total("bytes_used") == result.bytes_used


@pytest.mark.parametrize("agreed", [False, True])
async def test_restart_keeps_a_file_that_may_be_another(
    tmp_path: Path, agreed: bool
) -> None:
    server = slow_server()
    async with bench(server, tmp_path) as item:
        await item.pause_early()
        (tmp_path / "file.bin.part").unlink()
        # Takes a new inode while the old number may be free again.
        (tmp_path / "blocker").write_text("")
        (tmp_path / "file.bin.part").write_text("mine")
        options = ResumeOptions(restart=True, delete_replaced=agreed)
        result = await (await item.again(options)).run()
    assert result.path.read_bytes() == server.data
    assert (tmp_path / "file.bin.part").exists() is not agreed


async def test_complete_part_file_needs_no_network(tmp_path: Path) -> None:
    server = FileServer(random_file())
    wrong = Checksum("sha256", "0" * 64)
    async with bench(server, tmp_path, checksum=wrong) as item:
        with pytest.raises(DownloadError, match="checksum is wrong"):
            await (await item.again()).run()
        server.requests.clear()
        with pytest.raises(DownloadError, match="checksum is wrong"):
            await (await item.again()).run()
        assert (await item.record()).state is DownloadState.FAILED
        assert server.requests == []


async def test_kill_just_before_the_rename(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def killed(*_: object) -> None:
        raise RuntimeError

    server = FileServer(random_file())
    async with bench(server, tmp_path) as item:
        with monkeypatch.context() as patch:
            patch.setattr(downloader, "move_to_free_name", killed)
            with pytest.raises(RuntimeError):
                await (await item.again()).run()
        # The name is only recorded. No empty file holds it.
        assert os.listdir(tmp_path) == ["file.bin.part"]
        result = await (await item.again()).run()
    check_saved(result, server)
    assert os.listdir(tmp_path) == ["file.bin"]


async def test_kill_just_after_the_rename(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def killed(*_: object) -> None:
        raise RuntimeError

    server = FileServer(random_file())
    async with bench(server, tmp_path) as item:
        with monkeypatch.context() as patch:
            patch.setattr(DownloadStore, "complete", killed)
            with pytest.raises(RuntimeError):
                await (await item.again()).run()
        server.requests.clear()
        result = await (await item.again()).run()
        record = await item.record()
        assert record.state is DownloadState.COMPLETED
        # Recorded before the rename, so the file is not read a second time.
        assert record.sha256 == hashlib.sha256(server.data).hexdigest()
        assert record.checksum_result is ChecksumResult.NOT_GIVEN
    check_saved(result, server)
    assert result.path.name == "file.bin"
    assert server.requests == []


@pytest.mark.parametrize("how", ["restart", "cancel"])
async def test_empty_file_of_the_user_is_never_deleted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    """The record names this path after the kill, but the file there is not ours."""

    def killed(*_: object) -> None:
        raise RuntimeError

    server = FileServer(random_file())
    mine = tmp_path / "file.bin"
    async with bench(server, tmp_path) as item:
        with monkeypatch.context() as patch:
            patch.setattr(downloader, "move_to_free_name", killed)
            with pytest.raises(RuntimeError):
                await (await item.again()).run()
        mine.touch()
        if how == "cancel":
            await cancel(item.store, item.number, delete_replaced=False)
            assert os.listdir(tmp_path) == ["file.bin"]
        else:
            result = await (await item.again(RESTART)).run()
            assert result.path.name == "file (1).bin"
            check_saved(result, server)
    assert mine.read_bytes() == b""


async def test_name_that_is_taken_in_the_last_moment(tmp_path: Path) -> None:
    class Race(LinuxDisk):
        """Somebody creates the file just before we rename ours."""

        def move_to_free_name(self, source: Path, target: Path) -> bool:
            if target.name != "file (2).bin":
                target.touch()
            return super().move_to_free_name(source, target)

    server = FileServer(random_file())
    async with downloading(server, tmp_path, disk=Race()) as (download, _):
        result = await download.run()
    check_saved(result, server)
    assert result.path.name == "file (2).bin"
    assert sorted(os.listdir(tmp_path)) == ["file (1).bin", "file (2).bin", "file.bin"]
    assert (tmp_path / "file.bin").stat().st_size == 0


async def test_last_network_disappears_before_the_link_check(tmp_path: Path) -> None:
    class Flickering(FakeNetworks):
        """There when Splice waits for it, and gone when the check lists it."""

        looks = 0

        async def list_interfaces(self) -> list[NetworkInterface]:
            self.looks += 1
            return [] if self.looks in (2, 3) else self.interfaces

    server = FileServer(random_file(500_000))
    platform = networks(2)
    assert isinstance(platform.network_source, FakeNetworks)
    source = Flickering(*platform.network_source.interfaces)
    async with bench(
        server, tmp_path, replace(platform, network_source=source)
    ) as item:
        check_saved(await (await item.again()).run(), server)
    assert sum("Waiting for one" in text for text in item.told) == 1


async def test_waiting_without_a_limit_for_a_network(tmp_path: Path) -> None:
    server = slow_server()
    async with bench(server, tmp_path) as item:
        source = item.platform.network_source
        assert isinstance(source, FakeNetworks)
        everything = source.interfaces[:]
        source.interfaces.clear()
        running = asyncio.create_task((await item.again()).run())
        await until_state(item, DownloadState.WAITING_FOR_NETWORK)
        source.interfaces.extend(everything)
        await until_state(item, DownloadState.DOWNLOADING)
        source.interfaces.clear()
        await until_state(item, DownloadState.WAITING_FOR_NETWORK)
        await asyncio.sleep(item.limits.no_network_seconds * 1.5)
        assert not running.done()
        source.interfaces.extend(everything)
        check_saved(await running, server)
        assert (await item.record()).state is DownloadState.COMPLETED
    assert sum("Waiting for one" in text for text in item.told) == 2


async def test_pausing_while_waiting(tmp_path: Path) -> None:
    async with bench(slow_server(), tmp_path, networks(0)) as item:
        download = await item.again()
        running = asyncio.create_task(download.run())
        await until_state(item, DownloadState.WAITING_FOR_NETWORK)
        download.pause()
        with pytest.raises(asyncio.CancelledError):
            await running
        assert (await item.record()).state is DownloadState.PAUSED


async def test_download_in_one_go_cannot_be_continued(tmp_path: Path) -> None:
    server = FileServer(random_file())
    go_on = asyncio.Event()

    async def trick(request: web.Request, _: int) -> web.StreamResponse:
        response = web.StreamResponse(headers=server.headers())
        response.content_length = len(server.data)
        await response.prepare(request)
        if "Range" not in request.headers:
            await response.write(server.data[:2_000_000])
            await go_on.wait()
            await response.write(server.data[2_000_000:])
        return response

    server.trick = trick
    async with bench(server, tmp_path) as item:
        download = await item.again()
        running = asyncio.create_task(download.run())
        async with asyncio.timeout(10):
            while not download.progress().done_bytes:  # noqa: ASYNC110
                await asyncio.sleep(0.005)
        download.pause()
        await asyncio.wait({running})
        await refused(item, "could not send the file in parts")
        assert (tmp_path / "file.bin.part").stat().st_size > 0
        go_on.set()
        check_saved(await (await item.again(RESTART)).run(), server)


async def test_server_that_stops_sending_parts(tmp_path: Path) -> None:
    server = slow_server()

    async def trick(request: web.Request, _: int) -> web.Response:
        assert is_check(request)
        return web.Response(body=server.data, headers=server.headers())

    async with bench(server, tmp_path) as item:
        await item.pause_early()
        server.trick = trick
        await refused(item, "does not send parts of the file now")
