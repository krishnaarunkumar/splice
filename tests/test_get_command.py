"""What `splice get` prints and returns."""

import asyncio
import hashlib
import os
import re
import threading
from pathlib import Path

import pytest
from aiohttp import web
from engine_fakes import FileServer, downloading, is_check, random_file
from link_fakes import networks, serve

from downloader.cli import build_parser
from downloader.engine.command import (
    ProgressPrinter,
    format_network_totals,
    format_progress,
    format_size,
    run_get,
)
from downloader.engine.downloader import NetworkProgress, Progress
from downloader.engine.local_linux import linux_system
from downloader.engine.member import Member, NetworkStatus
from downloader.engine.models import Checksum, DownloadRequest
from downloader.netif.models import NetworkIdentity, NetworkType
from downloader.store.models import NetworkRecord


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
    assert "Complete, checksum not provided." in output.out
    assert "checksum:" not in output.out
    assert "Verified" not in output.out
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


@pytest.mark.parametrize("right", [True, False])
async def test_result_of_the_checksum(
    tmp_path: Path, state: Path, capsys: pytest.CaptureFixture[str], right: bool
) -> None:
    server = FileServer(random_file())
    digest = hashlib.sha256(server.data).hexdigest()
    given = digest if right else "0" * 64
    async with serve(server.handle) as base:
        request = DownloadRequest(
            f"{base}/f.bin", tmp_path, checksum=Checksum("sha256", given)
        )
        code = await asyncio.to_thread(
            run_get, networks(1), linux_system(state), request
        )
    output = capsys.readouterr()
    assert "not provided" not in output.out
    if right:
        assert code == 0
        assert "Verified: the sha256 checksum is right." in output.out
    else:
        assert code == 1
        assert "Verified:" not in output.out
        assert f"Expected: {given}" in output.err
        assert f"Found:    {digest}" in output.err
        # Trying again could not help, so it is not offered.
        assert "Start again from zero: `splice retry 1 --restart`" in output.out
        assert "Try again" not in output.out


@pytest.mark.parametrize(("kind", "name"), [("md5", "MD5"), ("sha1", "SHA-1")])
async def test_weak_checksum_is_not_called_verified(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], kind: str, name: str
) -> None:
    server = FileServer(random_file())
    checksum = Checksum(kind, hashlib.new(kind, server.data).hexdigest())
    async with serve(server.handle) as base:
        request = DownloadRequest(f"{base}/f.bin", tmp_path, checksum=checksum)
        system = linux_system(tmp_path / "state")
        code = await asyncio.to_thread(run_get, networks(1), system, request)
    output = capsys.readouterr().out
    assert code == 0
    assert f"Matches the {name} checksum." in output
    assert "Verified" not in output


@pytest.mark.parametrize("given", [True, False])
async def test_progress_of_reading_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, given: bool
) -> None:
    server = FileServer(random_file())
    digest = hashlib.sha256(server.data).hexdigest()
    good = Checksum("sha256", digest) if given else None
    seen: list[str] = []
    threads: set[int] = set()
    real = os.pread

    def pread(descriptor: int, size: int, offset: int) -> bytes:
        threads.add(threading.get_ident())
        seen.append(format_progress(download.progress())[0])
        return real(descriptor, size, offset)

    monkeypatch.setattr("downloader.engine.storage._HASH_STEP", 1_000_000)
    monkeypatch.setattr(os, "pread", pread)
    async with downloading(server, tmp_path, checksum=good) as (download, _):
        result = await download.run()
        assert download.progress().verified_bytes is None
    assert result.verified == ("sha256" if given else None)
    assert threading.get_ident() not in threads
    # Without a checksum nothing is compared, so the words must not say it.
    action = (
        "Verifying the checksum" if given else "Reading the file for its fingerprint"
    )
    assert {line.partition(":")[0] for line in seen} == {action}
    percents = [line.partition(": ")[2].split()[0] for line in seen]
    assert percents == ["0%", "32%", "65%", "97%", "100%"]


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
                    1,
                    "My phone",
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


def on_screen(output: str) -> list[str]:
    """What a terminal shows, for the few control codes that we use."""
    rows, row, column = [""], 0, 0
    codes = r"(\x1b\[(?:\?7[lh]|J|(\d+)A)|\r|\n)|([^\x1b\r\n]+)"
    for code, count, text in re.findall(codes, output):
        if text:
            rows[row] = rows[row][:column].ljust(column) + text
            column += len(text)
        elif code == "\r":
            column = 0
        elif code == "\n":
            row, column = row + 1, 0
            rows += [""] * (row + 1 - len(rows))
        elif count:
            row -= int(count)
        elif code.endswith("J"):
            rows[row:] = [rows[row][:column]]
    return [line for line in rows if line]


def test_nothing_is_left_of_the_progress_after_ctrl_c(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    printer = ProgressPrinter()
    printer.show(Progress(52, 100, ()))
    print("^C", end="")  # the terminal does this, not Splice
    printer.tell("The unfinished file is kept")
    assert on_screen(capsys.readouterr().out) == ["The unfinished file is kept"]


def totals(name: str, saved: int, pieces: int, extra: int) -> NetworkProgress:
    status = NetworkStatus.DOWNLOADING
    return NetworkProgress(
        1,
        name,
        name,
        "Wi-Fi",
        status,
        None,
        0,
        saved + extra,
        pieces,
        saved,
        extra,
        2048,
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
    member = Member(
        NetworkRecord(
            1, NetworkIdentity.by_name("usb0"), "usb0", NetworkType.USB_TETHER
        )
    )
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
