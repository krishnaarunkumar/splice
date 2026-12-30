"""Whole downloads over fake networks, from a server that causes trouble."""

import asyncio
import hashlib
import os
import random
from collections.abc import Callable
from pathlib import Path

import pytest
from aiohttp import web
from engine_fakes import (
    KB,
    QUICK,
    FileServer,
    check_saved,
    downloading,
    is_check,
    random_file,
    saved_state,
)
from fakes import FakeNetworks
from link_fakes import networks

from downloader.engine.downloader import LinkRefusedError
from downloader.engine.member import NetworkStatus
from downloader.engine.models import (
    Checksum,
    DownloadError,
    Limits,
    RemoteFileChangedError,
)
from downloader.engine.states import DownloadState
from downloader.engine.storage import ChecksumMismatchError, PartFile, write_at
from downloader.netif.source import Platform


def fake_source(platform: Platform) -> FakeNetworks:
    assert isinstance(platform.network_source, FakeNetworks)
    return platform.network_source


async def until(condition: Callable[[], object]) -> None:
    async with asyncio.timeout(10):
        while not condition():  # noqa: ASYNC110
            await asyncio.sleep(0.005)


async def failing(
    server: FileServer, folder: Path, match: str, limits: Limits = QUICK
) -> None:
    async with downloading(server, folder, limits=limits) as (download, _):
        with pytest.raises(DownloadError, match=match) as error:
            await download.run()
    saved = await saved_state(folder)
    assert saved.record.state is DownloadState.FAILED
    assert saved.record.error == str(error.value)
    # Kept, with only recorded pieces that are really there.
    assert os.listdir(folder) == ["file.bin.part"]
    saved.check_pieces(server.data)


async def test_every_network_helps(tmp_path: Path) -> None:
    server = FileServer(random_file(), pause={0: 0.002, 1: 0.002, 2: 0.002})
    async with downloading(server, tmp_path, networks(3)) as (download, _):
        result = await download.run()
        progress = download.progress()
    check_saved(result, server)
    assert result.path.name == "file.bin"
    assert result.size == progress.done_bytes == progress.total_bytes
    assert all(item.pieces > 0 for item in progress.networks)
    # Each network also got one byte from the link check.
    assert result.bytes_used >= len(server.data) + 3


async def test_pieces_out_of_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def trick(request: web.Request, _: int) -> None:
        if not is_check(request):
            await asyncio.sleep(random.uniform(0, 0.1))

    written: list[int] = []

    def record(part: PartFile, data: bytearray, offset: int) -> None:
        written.append(offset)
        write_at(part, data, offset)

    monkeypatch.setattr("downloader.engine.network.write_at", record)
    server = FileServer(random_file(), trick)
    async with downloading(server, tmp_path) as (download, _):
        check_saved(await download.run(), server)
    assert written != sorted(written)
    assert len(written) == len(set(written))


async def test_fast_network_does_more(tmp_path: Path) -> None:
    server = FileServer(random_file(), pause={0: 0.001, 1: 0.03})
    async with downloading(server, tmp_path) as (download, _):
        check_saved(await download.run(), server)
        fast, slow = download.progress().networks
    assert fast.pieces > slow.pieces


async def test_network_lost_in_the_middle(tmp_path: Path) -> None:
    platform = networks(3)
    server = FileServer(random_file(), pause={0: 0.003, 1: 0.003, 2: 0.003})
    async with downloading(server, tmp_path, platform) as (download, _):
        async with asyncio.TaskGroup() as group:
            running = group.create_task(download.run())
            await until(lambda: download.progress().done_bytes)
            del fake_source(platform).interfaces[1]
        lost = download.progress().networks[1]
        check_saved(running.result(), server)
    assert lost.status is NetworkStatus.DISCONNECTED


async def test_network_joins_after_a_check(tmp_path: Path) -> None:
    platform = networks(2)
    source = fake_source(platform)
    late = source.interfaces.pop()
    server = FileServer(random_file(), pause={0: 0.01, 1: 0.001})
    async with downloading(server, tmp_path, platform) as (download, _):
        async with asyncio.TaskGroup() as group:
            running = group.create_task(download.run())
            await until(lambda: download.progress().done_bytes)
            source.interfaces.append(late)
        check_saved(running.result(), server)
        assert download.progress().networks[1].pieces > 0
    from_late = [wanted for number, _, wanted in server.requests if number == 1]
    assert from_late[0] == "bytes=0-0"


async def test_network_with_another_file_may_not_join(tmp_path: Path) -> None:
    async def trick(request: web.Request, number: int) -> web.Response | None:
        if number == 0:
            return None
        return web.Response(
            status=206, body=b"x", headers={"Content-Range": "bytes 0-0/5"}
        )

    platform = networks(2)
    source = fake_source(platform)
    late = source.interfaces.pop()
    server = FileServer(random_file(), trick, pause={0: 0.005})
    async with downloading(server, tmp_path, platform) as (download, _):
        async with asyncio.TaskGroup() as group:
            running = group.create_task(download.run())
            await until(lambda: download.progress().done_bytes)
            source.interfaces.append(late)
        check_saved(running.result(), server)
        assert download.progress().networks[1].pieces == 0


async def test_connected_networks_that_all_stop_working(tmp_path: Path) -> None:
    """Unlike no network at all, this ends: waiting would hide the problem."""

    parts = 0

    async def trick(request: web.Request, _: int) -> web.Response | None:
        nonlocal parts
        parts += not is_check(request)
        if parts < 5:
            return None
        assert request.transport is not None
        request.transport.abort()
        return web.Response()

    server = FileServer(random_file(), trick)
    await failing(server, tmp_path, "No network has worked")


async def test_all_networks_lost_and_back(tmp_path: Path) -> None:
    platform = networks(2)
    source = fake_source(platform)
    server = FileServer(random_file(), pause={0: 0.005, 1: 0.005})
    async with downloading(server, tmp_path, platform) as (download, _):
        async with asyncio.TaskGroup() as group:
            running = group.create_task(download.run())
            await until(lambda: download.progress().done_bytes)
            before = source.interfaces[:]
            source.interfaces.clear()
            await asyncio.sleep(0.2)
            source.interfaces.extend(before)
        check_saved(running.result(), server)


async def test_server_drops_connections(tmp_path: Path) -> None:
    server = FileServer(random_file())
    requests = 0

    async def trick(request: web.Request, number: int) -> web.StreamResponse | None:
        nonlocal requests
        requests += not is_check(request)
        if is_check(request) or requests % 3:
            return None
        return await server.send(request, number, stop_after=40 * KB)

    server.trick = trick
    async with downloading(server, tmp_path) as (download, _):
        result = await download.run()
    check_saved(result, server)
    # Bytes of broken pieces were received, so they count as used.
    assert result.bytes_used > len(server.data) + 2
    items = download.progress().networks
    assert sum(item.saved_bytes for item in items) == len(server.data)
    # The two other bytes came from the link check.
    extra = sum(item.extra_bytes for item in items)
    assert extra == result.bytes_used - len(server.data) - 2


async def test_slow_last_piece_is_fetched_twice(tmp_path: Path) -> None:
    # The slow network would need about 3 seconds for its first piece.
    server = FileServer(random_file(1500 * KB), pause={0: 0.005, 1: 0.2})
    async with (
        downloading(server, tmp_path, connections=1) as (download, _),
        asyncio.timeout(5),
    ):
        result = await download.run()
        fast, slow = download.progress().networks
    check_saved(result, server)
    assert slow.pieces == 0
    assert slow.saved_bytes == 0
    assert slow.extra_bytes == slow.bytes_used - 1 > 0
    assert result.bytes_used == fast.bytes_used + slow.bytes_used
    assert result.bytes_used > len(server.data) + 2
    ranges = [wanted for _, _, wanted in server.requests if wanted != "bytes=0-0"]
    assert len(ranges) == len(set(ranges)) + 1


async def test_failed_network_does_not_stop_the_others(tmp_path: Path) -> None:
    async def trick(request: web.Request, number: int) -> web.Response | None:
        if number == 1 and not is_check(request):
            return web.Response(status=500)
        return None

    server = FileServer(random_file(), trick, pause={0: 0.003})
    async with downloading(server, tmp_path) as (download, _):
        check_saved(await download.run(), server)
        assert download.progress().networks[0].pieces > 0


async def test_failed_piece_is_tried_on_another_network(tmp_path: Path) -> None:
    """Network 0 never delivers the second piece, but works for all others."""
    failed: list[str] = []

    async def trick(request: web.Request, number: int) -> web.Response | None:
        wanted = request.headers["Range"]
        if number == 0 and wanted.startswith(f"bytes={256 * KB}-"):
            failed.append(wanted)
            return web.Response(status=500)
        return None

    limits = Limits(piece_failures=1, first_wait=0.01, poll_seconds=0.02)
    server = FileServer(random_file(), trick, pause={0: 0.002, 1: 0.004})
    async with downloading(server, tmp_path, limits=limits) as (download, _):
        check_saved(await download.run(), server)


async def test_piece_that_always_fails_ends_the_download(tmp_path: Path) -> None:
    failures = 0

    async def trick(request: web.Request, _: int) -> web.Response | None:
        nonlocal failures
        if request.headers["Range"].startswith(f"bytes={256 * KB}-"):
            failures += 1
            return web.Response(status=500)
        return None

    await failing(FileServer(random_file(), trick), tmp_path, "part of the file failed")
    assert failures >= QUICK.piece_failures


@pytest.mark.parametrize("status", [429, 503])
async def test_busy_replies_are_not_piece_failures(tmp_path: Path, status: int) -> None:
    """More busy replies for one piece than its limit of real failures."""
    busy = 0

    async def trick(request: web.Request, _: int) -> web.Response | None:
        nonlocal busy
        if request.headers["Range"].startswith(f"bytes={256 * KB}-") and busy < 15:
            busy += 1
            return web.Response(status=status)
        return None

    limits = Limits(
        piece_failures=2,
        network_failures=100,
        first_wait=0.005,
        longest_wait=0.01,
        poll_seconds=0.02,
    )
    server = FileServer(random_file(), trick)
    async with downloading(server, tmp_path, limits=limits) as (download, _):
        check_saved(await download.run(), server)
    assert busy == 15


@pytest.mark.parametrize("breaks_first", [False, True])
async def test_lost_networks_are_not_piece_failures(
    tmp_path: Path, breaks_first: bool
) -> None:
    """The network disappears while it works on the same piece, again and again.

    Its connection can also break shortly before Linux reports the loss.
    """
    platform = networks(1)
    source = fake_source(platform)
    interface = source.interfaces[0]
    stuck = asyncio.Event()
    losses = 0

    async def trick(request: web.Request, _: int) -> None:
        if not is_check(request) and losses < 4:
            stuck.set()
            if breaks_first:
                assert request.transport is not None
                request.transport.abort()
            await asyncio.sleep(60)

    limits = Limits(
        piece_failures=2, first_wait=0.01, recheck_seconds=0.01, poll_seconds=0.01
    )
    server = FileServer(random_file(200 * KB), trick)
    async with downloading(server, tmp_path, platform, limits=limits) as (download, _):
        async with asyncio.TaskGroup() as group:
            running = group.create_task(download.run())
            for _ in range(4):
                await stuck.wait()
                if breaks_first:
                    await until(lambda: download.progress().networks[0].note)
                source.interfaces.clear()
                await until(
                    lambda: (
                        download.progress().networks[0].status
                        is NetworkStatus.DISCONNECTED
                    )
                )
                losses += 1
                stuck.clear()
                source.interfaces.append(interface)
        check_saved(running.result(), server)


async def test_retry_after_pauses_only_its_own_network(tmp_path: Path) -> None:
    times: list[float] = []
    loop = asyncio.get_running_loop()

    async def trick(request: web.Request, number: int) -> web.Response | None:
        if number == 0 or is_check(request):
            return None
        times.append(loop.time())
        if len(times) == 1:
            return web.Response(status=429, headers={"Retry-After": "1"})
        return None

    server = FileServer(random_file(), trick, pause={0: 0.02, 1: 0.001})
    async with downloading(server, tmp_path, connections=1) as (download, _):
        check_saved(await download.run(), server)
        first, _second = download.progress().networks
    assert first.pieces > 0
    assert len(times) > 1
    assert times[1] - times[0] >= 1


@pytest.mark.parametrize("etag", ['"v1"', None])
async def test_changed_file_stops_the_download(
    tmp_path: Path, etag: str | None
) -> None:
    """With a strong ETag, or else with only the date to go by."""
    server = FileServer(
        random_file(), etag=etag, last_modified="Mon, 28 Dec 2026 10:00:00 GMT"
    )
    sent = 0

    async def trick(request: web.Request, _: int) -> None:
        nonlocal sent
        sent += not is_check(request)
        if sent == 5:
            server.last_modified = "Tue, 29 Dec 2026 10:00:00 GMT"
            server.etag = etag and '"v2"'

    server.trick = trick
    async with downloading(server, tmp_path) as (download, _):
        with pytest.raises(RemoteFileChangedError):
            await download.run()
    assert os.listdir(tmp_path) == ["file.bin.part"]


async def test_single_200_reply_is_only_a_failed_piece(tmp_path: Path) -> None:
    server = FileServer(random_file())
    offered = 0

    async def trick(request: web.Request, _: int) -> web.Response | None:
        nonlocal offered
        if is_check(request) or offered:
            return None
        offered += 1
        return web.Response(body=server.data, headers=server.headers())

    server.trick = trick
    async with downloading(server, tmp_path) as (download, _):
        result = await download.run()
    check_saved(result, server)
    assert offered == 1
    # Nothing of the 200 reply was read. (A duplicate would add its own bytes.)
    assert result.bytes_used < 2 * len(server.data)


async def test_expired_address_is_renewed_once_per_network(tmp_path: Path) -> None:
    server = FileServer(random_file(), pause={0: 0.002, 1: 0.002})
    valid = 1
    served = 0

    async def trick(request: web.Request, _: int) -> web.Response | None:
        nonlocal valid, served
        if request.path == "/file.bin":
            # Slow, so that all workers of a network wait for the same renewal.
            await asyncio.sleep(0.05)
            raise web.HTTPFound(f"/real/{valid}/file.bin?token=secret")
        if is_check(request):
            return None
        served += 1
        if served == 9:
            valid = 2
        if request.path != f"/real/{valid}/file.bin":
            return web.Response(status=403)
        return None

    server.trick = trick
    async with downloading(server, tmp_path, connections=4) as (download, _):
        check_saved(await download.run(), server)
    original = [number for number, path, _ in server.requests if path == "/file.bin"]
    # One for the link check and one renewal, not one for every worker.
    assert original.count(0) <= 2
    assert original.count(1) <= 2
    assert len(original) > 2


async def test_real_refusal_stops_with_a_clear_message(tmp_path: Path) -> None:
    served = 0

    async def trick(request: web.Request, _: int) -> web.Response | None:
        nonlocal served
        served += 1
        return web.Response(status=403) if served > 6 else None

    await failing(FileServer(random_file(), trick), tmp_path, "refused access")


async def test_changed_file_is_noticed_while_renewing(tmp_path: Path) -> None:
    server = FileServer(random_file())

    async def trick(request: web.Request, _: int) -> web.Response | None:
        if is_check(request):
            return None
        server.etag = '"v2"'
        return web.Response(status=403)

    server.trick = trick
    await failing(server, tmp_path, "changed during the download")


async def test_cancelling_keeps_the_file(tmp_path: Path) -> None:
    server = FileServer(random_file(), pause={0: 0.01, 1: 0.01})
    async with downloading(server, tmp_path) as (download, _):
        running = asyncio.create_task(download.run())
        await until(lambda: download.progress().done_bytes)
        assert os.listdir(tmp_path) == ["file.bin.part"]
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running
    assert os.listdir(tmp_path) == ["file.bin.part"]
    saved = await saved_state(tmp_path)
    assert saved.record.state is DownloadState.PAUSED
    assert saved.pieces
    saved.check_pieces(server.data)


async def test_disk_error_ends_the_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(*_: object) -> int:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "pwrite", full)
    await failing(FileServer(random_file()), tmp_path, "disk is full")


async def test_checksum_and_existing_file(tmp_path: Path) -> None:
    server = FileServer(random_file())
    (tmp_path / "file.bin").write_text("mine")
    good = Checksum("sha256", hashlib.sha256(server.data).hexdigest())
    async with downloading(server, tmp_path, checksum=good) as (download, _):
        result = await download.run()
    check_saved(result, server)
    assert result.path.name == "file (1).bin"
    assert (tmp_path / "file.bin").read_text() == "mine"

    wrong = Checksum("sha256", "0" * 64)
    async with downloading(server, tmp_path, checksum=wrong) as (download, _):
        with pytest.raises(ChecksumMismatchError):
            await download.run()
    assert sorted(os.listdir(tmp_path)) == [
        "file (1).bin",
        "file (2).bin.part",
        "file.bin",
    ]


async def test_only_chosen_networks_are_used(tmp_path: Path) -> None:
    server = FileServer(random_file())
    async with downloading(server, tmp_path, chosen=("net1",)) as (download, told):
        check_saved(await download.run(), server)
    assert {number for number, _, _ in server.requests} == {1}
    assert told == ["Using only net1, as you chose."]
    async with downloading(server, tmp_path, chosen=("nope",)) as (download, _):
        with pytest.raises(DownloadError, match="Not connected: nope"):
            await download.run()


async def test_only_connected_network_is_not_called_a_choice(tmp_path: Path) -> None:
    server = FileServer(random_file())
    async with downloading(server, tmp_path, networks(1)) as (download, told):
        check_saved(await download.run(), server)
    assert told == ["The link works, but only one network is connected."]


async def test_different_files_use_one_network(tmp_path: Path) -> None:
    async def trick(request: web.Request, number: int) -> web.Response | None:
        if number == 0:
            return None
        return web.Response(
            status=206, body=b"x", headers={"Content-Range": "bytes 0-0/5"}
        )

    server = FileServer(random_file(), trick)
    async with downloading(server, tmp_path) as (download, told):
        check_saved(await download.run(), server)
    assert any("Using only net0" in text for text in told)


async def test_link_without_a_file(tmp_path: Path) -> None:
    async def trick(_: web.Request, __: int) -> web.Response:
        return web.Response(status=404)

    async with downloading(FileServer(b"", trick), tmp_path) as (download, _):
        with pytest.raises(LinkRefusedError, match="not there"):
            await download.run()


@pytest.mark.parametrize("announced", [True, False])
@pytest.mark.parametrize("breaks", [0, 2])
async def test_server_without_ranges(
    tmp_path: Path, announced: bool, breaks: int
) -> None:
    server = FileServer(random_file())
    whole_requests = 0

    async def trick(request: web.Request, _: int) -> web.StreamResponse:
        nonlocal whole_requests
        response = web.StreamResponse(headers=server.headers())
        if announced:
            response.content_length = len(server.data)
        else:
            response.enable_chunked_encoding()
        await response.prepare(request)
        if "Range" in request.headers:
            return response
        whole_requests += 1
        half = len(server.data) // 2
        await response.write(server.data[:half])
        if whole_requests <= breaks:
            assert request.transport is not None
            request.transport.abort()
            return response
        await response.write(server.data[half:])
        return response

    server.trick = trick
    async with downloading(server, tmp_path) as (download, told):
        result = await download.run()
    check_saved(result, server)
    assert whole_requests == breaks + 1
    used = download.progress().networks[0]
    assert (used.pieces, used.saved_bytes) == (1, len(server.data))
    assert (used.extra_bytes > 0) == (breaks > 0)
    assert any("cannot send the file in parts" in text for text in told)
    assert {number for number, _, wanted in server.requests if not wanted} == {0}
