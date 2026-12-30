"""`splice replace-link`, and other networks for `splice resume`."""

import asyncio
import hashlib
from pathlib import Path

import pytest
from aiohttp import web
from engine_fakes import (
    Bench,
    FileServer,
    bench,
    check_saved,
    random_file,
    saved_state,
)
from link_fakes import serve

from downloader.engine.manage import run_continue
from downloader.engine.models import Checksum, DownloadError
from downloader.engine.replace import run_replace_link
from downloader.engine.states import DownloadState


def slow(data: bytes, etag: str | None = '"v1"') -> FileServer:
    return FileServer(data, pause={0: 0.003, 1: 0.003}, etag=etag)


def sum_of(data: bytes) -> Checksum:
    return Checksum("sha256", hashlib.sha256(data).hexdigest())


async def replace(item: Bench, url: str) -> int:
    return await asyncio.to_thread(
        run_replace_link, item.platform, item.local, item.number, url
    )


async def test_same_etag_is_accepted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old = slow(random_file())
    new = slow(old.data)
    expired = False

    async def trick(_: web.Request, __: int) -> web.Response | None:
        return web.Response(status=403) if expired else None

    old.trick = trick
    async with bench(old, tmp_path) as item, serve(new.handle) as base:
        await item.pause_early()
        before = await saved_state(tmp_path)
        expired = True
        with pytest.raises(DownloadError):
            await (await item.again()).run()
        assert await replace(item, f"{base}/other-name.bin?token=hidden") == 0
        output = capsys.readouterr().out
        assert "Warning" not in output
        assert "Continue with `splice retry 1`" in output
        assert "hidden" not in output
        after = await saved_state(tmp_path)
        assert after.pieces == before.pieces
        assert after.record.part == before.record.part
        old.requests.clear()
        result = await (await item.again()).run()
    check_saved(result, new)
    assert result.path.name == "file.bin"
    assert result.earlier_bytes > 0
    assert old.requests == []


async def refused(
    item: Bench, url: str, reason: str, capsys: pytest.CaptureFixture[str]
) -> None:
    before = await item.record()
    capsys.readouterr()
    assert await replace(item, url) == 1
    assert reason in capsys.readouterr().err
    assert await item.record() == before


@pytest.mark.parametrize("etag", ['"v2"', None])
async def test_other_etag_needs_a_checksum(
    tmp_path: Path, etag: str | None, capsys: pytest.CaptureFixture[str]
) -> None:
    old = slow(random_file())
    async with bench(old, tmp_path) as item, serve(slow(old.data, etag).handle) as base:
        await item.pause_early()
        await refused(item, f"{base}/f", "not the same ETag", capsys)


@pytest.mark.parametrize("etag", ['"v2"', None])
@pytest.mark.parametrize("honest", [True, False])
async def test_checksum_decides_about_another_etag(
    tmp_path: Path, etag: str | None, honest: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    old = slow(random_file())
    new = slow(old.data if honest else random_file(), etag)
    async with (
        bench(old, tmp_path, checksum=sum_of(old.data)) as item,
        serve(new.handle) as base,
    ):
        await item.pause_early()
        assert await replace(item, f"{base}/f") == 0
        assert "The checksum will decide at the end" in capsys.readouterr().out
        # Resume compares with the ETag of the new server from now on.
        download = await item.again()
        if honest:
            check_saved(await download.run(), old)
        else:
            with pytest.raises(DownloadError, match="checksum is wrong"):
                await download.run()
            assert not (tmp_path / "file.bin").exists()
    assert new.requests


async def test_other_size_is_refused_even_with_a_checksum(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old = slow(random_file())
    async with (
        bench(old, tmp_path, checksum=sum_of(old.data)) as item,
        serve(slow(old.data + b"x").handle) as base,
    ):
        await item.pause_early()
        await refused(item, f"{base}/f", "gives another file", capsys)


async def test_useless_links_change_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old = slow(random_file())

    async def handler(request: web.Request) -> web.Response:
        if request.path == "/whole":
            return web.Response(body=old.data, headers=old.headers())
        return web.Response(status=404)

    async with bench(old, tmp_path) as item, serve(handler) as base:
        await refused(item, f"{base}/f", "nothing that a new link could", capsys)
        await item.pause_early()
        await refused(item, f"{base}/missing", "the file is not there", capsys)
        await refused(item, f"{base}/whole", "does not send parts", capsys)
        await refused(item, "ftp://a/b", "not a web address", capsys)
        lock = item.local.locks.try_lock(item.number)
        assert lock is not None
        await refused(item, f"{base}/f", "running in another terminal", capsys)
        lock.release()
        await (await item.again()).run()
        await refused(item, f"{base}/f", "already complete", capsys)


async def test_resume_with_other_networks(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    server = slow(random_file())

    async def resume(item: Bench, chosen: tuple[str, ...] | None) -> int:
        return await asyncio.to_thread(
            lambda: run_continue(
                item.platform, item.local, item.number, retry=False, networks=chosen
            )
        )

    async with bench(server, tmp_path) as item:
        await item.pause_early()
        before = await item.record()
        assert await resume(item, ("wrong",)) == 1
        assert "Not connected: wrong" in capsys.readouterr().err
        assert await item.record() == before

        server.requests.clear()
        assert await resume(item, ("net1",)) == 0
        assert {number for number, _, _ in server.requests} == {1}
        assert (await item.record()).request.networks == ("net1",)
    assert (tmp_path / "file.bin").read_bytes() == server.data


async def test_resume_goes_back_to_all_networks(tmp_path: Path) -> None:
    server = slow(random_file())
    async with bench(server, tmp_path) as item:
        await item.store.set_networks(item.number, ("net0",))
        await item.pause_early()
        assert {number for number, _, _ in server.requests} == {0}
        code = await asyncio.to_thread(
            lambda: run_continue(
                item.platform, item.local, item.number, retry=False, networks=()
            )
        )
        assert code == 0
        assert (await item.record()).request.networks is None
        assert (await item.record()).state is DownloadState.COMPLETED
    assert {number for number, _, _ in server.requests} == {0, 1}
