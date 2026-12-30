"""What `splice get` prints and returns."""

import asyncio
from pathlib import Path

import pytest
from aiohttp import web
from engine_fakes import FileServer, is_check, random_file
from link_fakes import networks, serve

from downloader.cli import build_parser
from downloader.engine.command import (
    format_network_totals,
    format_progress,
    format_size,
    run_get,
)
from downloader.engine.downloader import NetworkProgress, Progress
from downloader.engine.local_linux import linux_system
from downloader.engine.member import Member, NetworkStatus
from downloader.engine.models import Checksum, DownloadRequest
from downloader.netif.models import NetworkType


@pytest.fixture
def state(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("state")


async def test_download_is_reported_without_secrets(
    tmp_path: Path, state: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    async def trick(request: web.Request, _: int) -> None:
        if request.path == "/start":
            raise web.HTTPFound("/real.bin?signature=hidden2")

    server = FileServer(random_file(), trick)
    async with serve(server.handle) as base:
        request = DownloadRequest(f"{base}/start?token=hidden1", tmp_path)
        # run_get starts its own event loop, so it needs its own thread.
        code = await asyncio.to_thread(
            run_get, networks(2), linux_system(state), request
        )
    output = capsys.readouterr()
    assert code == 0
    assert (tmp_path / "real.bin").read_bytes() == server.data
    assert "100%" in output.out
    assert "net0" in output.out
    assert "net1" in output.out
    assert f"Saved: {tmp_path / 'real.bin'}" in output.out
    assert "Duplicated or retried in total: " in output.out
    assert "%" in output.out.partition("Saved: ")[2]
    assert "hidden" not in output.out + output.err


async def test_failure_is_explained(
    tmp_path: Path, state: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    async def handler(_: web.Request) -> web.Response:
        return web.Response(status=404)

    async with serve(handler) as base:
        request = DownloadRequest(f"{base}/f?token=hidden", tmp_path)
        code = await asyncio.to_thread(
            run_get, networks(1), linux_system(state), request
        )
    error = capsys.readouterr().err
    assert code == 1
    assert "splice: The server answered, but the file is not there." in error
    assert "hidden" not in error


async def test_kept_file_is_named_after_a_failure(
    tmp_path: Path, state: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    server = FileServer(random_file())

    async def trick(request: web.Request, _: int) -> None:
        if not is_check(request):
            server.etag = '"v2"'

    server.trick = trick
    async with serve(server.handle) as base:
        request = DownloadRequest(f"{base}/f.bin?token=hidden", tmp_path)
        code = await asyncio.to_thread(
            run_get, networks(1), linux_system(state), request
        )
    output = capsys.readouterr()
    assert code == 1
    assert f"The unfinished file is kept: {tmp_path / 'f.bin.part'}" in output.out
    assert "changed during the download" in output.err
    assert "hidden" not in output.out + output.err


def test_progress_lines() -> None:
    lines = format_progress(
        Progress(
            999,
            1000,
            (
                NetworkProgress(
                    "usb0",
                    "USB tether",
                    NetworkStatus.WAITING,
                    "The server is busy (HTTP 429)",
                    2048,
                    5 * 1024 * 1024,
                    3,
                    4096,
                    0,
                    1024.0,
                ),
            ),
        )
    )
    assert lines[0] == "99%  999 bytes of 1000 bytes  2.0 KB/s"
    assert "usb0" in lines[1]
    assert "5.0 MB used" in lines[1]
    assert "3 pieces  waiting (The server is busy (HTTP 429))" in lines[1]
    assert "size unknown" in format_progress(Progress(5, None, ()))[0]


def totals(name: str, saved: int, pieces: int, extra: int) -> NetworkProgress:
    status = NetworkStatus.DOWNLOADING
    return NetworkProgress(
        name, "Wi-Fi", status, None, 0, saved + extra, pieces, saved, extra, 2048
    )


def test_totals_of_each_network() -> None:
    lines = format_network_totals(
        [totals("wlan0", 3000, 3, 0), totals("usb0", 1000, 1, 250)]
    )
    assert [" ".join(line.split()) for line in lines] == [
        "wlan0 3,000 bytes 75.0% 3 pieces average 2.0 KB/s",
        "usb0 1,000 bytes 25.0% 1 piece average 2.0 KB/s "
        "+ 250 bytes duplicated or retried",
        "Duplicated or retried in total: 250 bytes.",
    ]


def test_average_speed_leaves_out_the_time_away(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = 100.0
    monkeypatch.setattr("downloader.engine.member.time.monotonic", lambda: now)
    member = Member("usb0", NetworkType.USB_TETHER)
    assert member.average_speed() == 0
    member.join()
    member.stats.add_bytes(3000)
    now = 102.0
    member.leave()
    member.leave()
    now = 200.0
    assert member.average_speed() == 1500
    member.join()
    now = 201.0
    assert member.average_speed() == 1000


def test_sizes() -> None:
    assert format_size(1023) == "1023 bytes"
    assert format_size(1536) == "1.5 KB"
    assert format_size(3 * 1024**4) == "3.0 TB"


def test_options() -> None:
    args = build_parser().parse_args(
        ["get", "http://a/b", "--networks", "wlan0, usb0", "--checksum", "0" * 64]
    )
    assert args.networks == ("wlan0", "usb0")
    assert args.checksum == Checksum("sha256", "0" * 64)
    assert args.connections == 2
    assert args.folder == Path()


@pytest.mark.parametrize(
    "option",
    [["--connections", "0"], ["--networks", "a,,b"], ["--checksum", "12"]],
)
def test_wrong_options(option: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(["get", "http://a/b", *option])
    assert option[0] in capsys.readouterr().err
