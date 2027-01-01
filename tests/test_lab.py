"""Tests on three simulated networks. Run them with `make lab-test`."""

import asyncio
import hashlib
import os
import random
import re
import signal
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

import pytest
from lab_tools import LINK, NAMES, Control, received_bytes

from downloader.engine.downloader import Download, DownloadResult
from downloader.engine.local_linux import LinuxDisk
from downloader.engine.models import DownloadRequest, Limits
from downloader.engine.storage import PartFile, write_at
from downloader.netif.models import NetworkInterface, Reachability
from downloader.netif.platform_linux import linux_platform
from downloader.netif.reachability import check_internet
from downloader.netif.session import open_session
from downloader.netif.watcher import NetworkMonitor
from downloader.probe.checker import check_link
from downloader.probe.models import CheckLimits, LinkResult, Outcome, Retry
from downloader.store.database import open_database
from downloader.store.downloads import DownloadStore

pytestmark = pytest.mark.lab

SERVER = "http://203.0.113.10"
CHECK_URL = "http://files.lab.test/generate_204"


async def interfaces() -> dict[str, NetworkInterface]:
    source = linux_platform(include_virtual=True).network_source
    return {item.name: item for item in await source.list_interfaces()}


def dns_queries(lab: Path, name: str) -> int:
    return (lab / f"dns-{name}.log").read_text().count("query files.lab.test")


async def download(name: str, start: int, size: int) -> bytes:
    binder = linux_platform().binder
    wanted = {"Range": f"bytes={start}-{start + size - 1}"}
    async with (
        open_session(name, [], binder) as session,
        session.get(f"{SERVER}/files/test.bin", headers=wanted) as response,
    ):
        assert response.status == 206
        return await response.read()


def test_lab_user_has_no_rights(lab: Path) -> None:
    status = Path("/proc/self/status").read_text()
    match = re.search(r"CapEff:\s+(\w+)", status)
    assert match is not None
    assert int(match[1], 16) == 0


async def test_all_networks_are_online(lab: Path) -> None:
    platform = linux_platform(include_virtual=True)
    found = await interfaces()
    assert list(found) == NAMES
    async with asyncio.TaskGroup() as group:
        checks = [
            group.create_task(check_internet(platform, item, CHECK_URL))
            for item in found.values()
        ]
    assert [task.result().reachability for task in checks] == [Reachability.ONLINE] * 3


async def test_parts_from_every_network_fit_together(lab: Path) -> None:
    size = 50_000
    async with asyncio.TaskGroup() as group:
        parts = [
            group.create_task(download(name, index * size, size))
            for index, name in enumerate(NAMES)
        ]
    expected = (lab / "files" / "test.bin").read_bytes()[: size * len(NAMES)]
    assert b"".join(task.result() for task in parts) == expected


@pytest.mark.parametrize("name", NAMES)
async def test_session_uses_only_its_own_network(lab: Path, name: str) -> None:
    size = 100_000
    before = {item: received_bytes(item) for item in NAMES}
    await download(name, 0, size)
    received = {item: received_bytes(item) - before[item] for item in NAMES}
    assert received.pop(name) >= size
    # Neighbour discovery may add a few packets, but no part of the file.
    assert all(count < size / 20 for count in received.values())


async def test_networks_with_the_same_ip_both_work(lab: Path) -> None:
    found = await interfaces()
    medium, slow = found["medium"], found["slow"]
    assert (medium.ip, medium.gateway) == (slow.ip, slow.gateway)
    async with asyncio.TaskGroup() as group:
        first = group.create_task(download("medium", 0, 20_000))
        second = group.create_task(download("slow", 20_000, 20_000))
    expected = (lab / "files" / "test.bin").read_bytes()[:40_000]
    assert first.result() + second.result() == expected
    # The file server sees each router's own address, so both routes were used.
    log = (lab / "http.log").read_text()
    assert "10.0.2.2 GET /files/test.bin bytes=0-19999 206" in log
    assert "10.0.3.2 GET /files/test.bin bytes=20000-39999 206" in log


async def test_lookup_uses_its_own_network(lab: Path) -> None:
    platform = linux_platform(include_virtual=True)
    before = {name: dns_queries(lab, name) for name in NAMES}
    await check_internet(platform, (await interfaces())["slow"], CHECK_URL)
    asked = {name: dns_queries(lab, name) - before[name] for name in NAMES}
    assert asked["slow"] >= 1
    assert asked["fast"] == asked["medium"] == 0


async def test_lookup_works_without_the_default_network(
    lab: Path, control: Control
) -> None:
    await control("unplug", "fast")
    found = await interfaces()
    assert list(found) == ["medium", "slow"]
    platform = linux_platform(include_virtual=True)
    status = await check_internet(platform, found["slow"], CHECK_URL)
    assert status.reachability is Reachability.ONLINE


async def test_unplugging_and_plugging_are_noticed_in_time(
    lab: Path, control: Control
) -> None:
    platform = linux_platform(include_virtual=True)
    monitor = NetworkMonitor(platform, CHECK_URL)

    async def wait_until_names_are(expected: set[str]) -> None:
        async with asyncio.timeout(3):
            while {item.interface.name for item in monitor.reports()} != expected:
                await monitor.updated.wait()
                monitor.updated.clear()

    async with asyncio.TaskGroup() as group:
        running = group.create_task(monitor.run())
        await wait_until_names_are({"fast", "medium", "slow"})
        await control("unplug", "medium")
        await wait_until_names_are({"fast", "slow"})
        await control("plug", "medium")
        await wait_until_names_are({"fast", "medium", "slow"})
        running.cancel()


async def test_strict_filter_is_explained(lab: Path, control: Control) -> None:
    await control("strict", "medium")
    platform = linux_platform(include_virtual=True)
    medium = (await interfaces())["medium"]
    status = await check_internet(platform, medium, CHECK_URL)
    assert status.reachability is Reachability.OFFLINE
    assert status.reason is not None
    assert "sudo sysctl -w net.ipv4.conf.medium.rp_filter=2" in status.reason

    await control("loose", "medium")
    status = await check_internet(platform, medium, CHECK_URL)
    assert status.reachability is Reachability.ONLINE


async def test_link_check_uses_every_network(lab: Path) -> None:
    platform = linux_platform(include_virtual=True)
    report = await check_link(platform, "http://files.lab.test/files/test.bin")
    assert report.result is LinkResult.READY_MULTI
    assert [item.interface_name for item in report.checks] == NAMES
    size = (lab / "files" / "test.bin").stat().st_size
    assert [item.reply.file and item.reply.file.size for item in report.checks] == [
        size
    ] * len(NAMES)


async def test_dead_network_dns_problem_and_working_network_are_told_apart(
    lab: Path, control: Control
) -> None:
    await control("cut", "fast")
    await control("mute-dns", "medium")
    platform = linux_platform(include_virtual=True, landmarks=[("203.0.113.10", 80)])
    limits = CheckLimits(connect_seconds=3, tries=2)
    report = await check_link(platform, LINK, limits=limits)
    assert [check.reply.outcome for check in report.checks] == [
        Outcome.NO_INTERNET,
        Outcome.DNS_FAILED,
        Outcome.RANGES,
    ]
    # Nobody has this address, so only the server is the problem on "slow".
    report = await check_link(platform, "http://203.0.113.99/f", limits=limits)
    assert [check.reply.outcome for check in report.checks] == [
        Outcome.NO_INTERNET,
        Outcome.NOT_CONNECTED,
        Outcome.NOT_CONNECTED,
    ]
    found = await interfaces()
    dead = await check_internet(platform, found["fast"], CHECK_URL)
    no_dns = await check_internet(platform, found["medium"], CHECK_URL)
    assert dead.reason is not None
    assert "Nothing else on the internet answers" in dead.reason
    assert no_dns.reason is not None
    assert "DNS lookup failed" in no_dns.reason
    assert "The network itself works" in no_dns.reason


Start = Callable[..., Awaitable[Download]]


@pytest.fixture
async def new_download(
    tmp_path_factory: pytest.TempPathFactory,
) -> AsyncIterator[Start]:
    state = tmp_path_factory.mktemp("state")
    async with open_database(state / "splice.db") as database:
        store = DownloadStore(database)

        async def create(folder: Path, limits: Limits | None = None) -> Download:
            platform = linux_platform(include_virtual=True)
            record = await store.add(DownloadRequest(LINK, folder))
            return Download(platform, record, store, LinuxDisk(), limits=limits)

        yield create


def same_as_original(lab: Path, result: DownloadResult) -> bool:
    original = (lab / "files" / "test.bin").read_bytes()
    saved = result.path.read_bytes()
    return hashlib.sha256(saved).digest() == hashlib.sha256(original).digest()


async def some_bytes(download: Download) -> None:
    async with asyncio.timeout(20):
        while not download.progress().done_bytes:  # noqa: ASYNC110
            await asyncio.sleep(0.02)


async def test_silent_network_is_asked_again(lab: Path, control: Control) -> None:
    platform = linux_platform(include_virtual=True)
    await control("strict", "slow")
    failed = asyncio.Event()
    retries: list[Retry] = []

    def on_retry(retry: Retry) -> None:
        retries.append(retry)
        failed.set()

    async with asyncio.TaskGroup() as group:
        checking = group.create_task(check_link(platform, LINK, on_retry=on_retry))
        await failed.wait()
        await control("loose", "slow")
    report = checking.result()
    assert {check.reply.outcome for check in report.checks} == {Outcome.RANGES}
    tries = {check.interface_name: check.tries for check in report.checks}
    assert tries["slow"] > 1
    assert "slow" in {retry.interface_name for retry in retries}


async def test_download_over_three_networks(
    lab: Path, tmp_path: Path, new_download: Start
) -> None:
    before = {name: received_bytes(name) for name in NAMES}
    # Wait for every network, or this small file may be done before a slow one joins.
    limits = Limits(link_check=CheckLimits())
    download = await new_download(tmp_path, limits)
    result = await download.run()
    assert same_as_original(lab, result)
    for item in download.progress().networks:
        assert item.bytes_used > 1
        # Our own count cannot be more than the kernel saw on that interface.
        assert received_bytes(item.name) - before[item.name] >= item.bytes_used


async def test_download_survives_a_lost_network(
    lab: Path, tmp_path: Path, control: Control, new_download: Start
) -> None:
    download = await new_download(tmp_path)
    async with asyncio.TaskGroup() as group:
        running = group.create_task(download.run())
        await some_bytes(download)
        await control("unplug", "fast")
    assert same_as_original(lab, running.result())


async def test_download_uses_a_new_network(
    lab: Path, tmp_path: Path, control: Control, new_download: Start
) -> None:
    await control("unplug", "fast")
    download = await new_download(tmp_path)
    async with asyncio.TaskGroup() as group:
        running = group.create_task(download.run())
        await some_bytes(download)
        await control("plug", "fast")
    assert same_as_original(lab, running.result())
    pieces = {item.name: item.pieces for item in download.progress().networks}
    assert pieces["fast"] > 0


async def test_download_waits_without_any_network(
    lab: Path, tmp_path: Path, control: Control, new_download: Start
) -> None:
    download = await new_download(tmp_path, Limits(no_network_seconds=3))
    async with asyncio.TaskGroup() as group:
        running = group.create_task(download.run())
        await some_bytes(download)
        for name in NAMES:
            await control("unplug", name)
        await asyncio.sleep(5)
        assert not running.done()
        await control("plug", "fast")
    assert same_as_original(lab, running.result())


async def test_download_while_networks_come_and_go(
    lab: Path,
    tmp_path: Path,
    control: Control,
    new_download: Start,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The small stress test: real interfaces disappear in the middle of pieces."""
    seed = os.environ.get("SPLICE_STRESS_SEED") or str(random.randrange(10**9))
    os.write(2, f"\nlab stress seed: {seed}\n".encode())
    choices = random.Random(seed)
    offsets: list[int] = []

    def record(part: PartFile, data: bytearray, offset: int) -> None:
        offsets.append(offset)
        write_at(part, data, offset)

    async def disturb() -> None:
        while True:
            name = choices.choice(NAMES)
            await asyncio.sleep(choices.uniform(0.2, 0.8))
            await control("unplug", name)
            await asyncio.sleep(choices.uniform(0.2, 0.8))
            await control("plug", name)

    monkeypatch.setattr("downloader.engine.network.write_at", record)
    download = await new_download(tmp_path, Limits(poll_seconds=0.2))
    async with asyncio.TaskGroup() as group:
        disturbing = group.create_task(disturb())
        result = await download.run()
        disturbing.cancel()
    assert same_as_original(lab, result)
    assert len(offsets) == len(set(offsets))
    pieces = sum(item.pieces for item in download.progress().networks)
    assert pieces == len(offsets)


async def test_get_command(
    lab: Path, tmp_path: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    state = tmp_path_factory.mktemp("state")
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "downloader", "get", LINK, "--include-virtual",
        "--folder", str(tmp_path), "--networks", "fast,medium",
        env={**os.environ, "XDG_STATE_HOME": str(state)},
        stdout=asyncio.subprocess.PIPE,
    )  # fmt: skip
    output, _ = await process.communicate()
    assert process.returncode == 0
    assert b"Saved: " in output
    assert b"slow" not in output
    original = (lab / "files" / "test.bin").read_bytes()
    assert (tmp_path / "test.bin").read_bytes() == original


async def test_pause_kill_and_resume_real_processes(
    lab: Path, tmp_path: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    state = tmp_path_factory.mktemp("state")

    async def start(*arguments: str) -> asyncio.subprocess.Process:
        return await asyncio.create_subprocess_exec(
            sys.executable, "-m", "downloader", *arguments, "--include-virtual",
            env={**os.environ, "XDG_STATE_HOME": str(state)},
            stdout=asyncio.subprocess.PIPE,
        )  # fmt: skip

    async def stop_after(
        process: asyncio.subprocess.Process, how: int, more: int
    ) -> str:
        """Wait for more saved pieces, stop the program and give the state."""
        async with open_database(state / "splice" / "splice.db") as database:
            store = DownloadStore(database)
            before = len(await store.completed_pieces(1))
            async with asyncio.timeout(20):
                while len(await store.completed_pieces(1)) < before + more:  # noqa: ASYNC110
                    await asyncio.sleep(0.05)
            process.send_signal(how)
            await process.communicate()
            return (await store.get(1)).state

    get = await start("get", LINK, "--networks", "medium", "--folder", str(tmp_path))
    assert await stop_after(get, signal.SIGTERM, 2) == "paused"
    assert get.returncode == 128 + signal.SIGTERM
    resume = await start("resume", "1")
    assert await stop_after(resume, signal.SIGKILL, 2) == "downloading"
    resume = await start("resume", "1")
    output, _ = await resume.communicate()
    assert resume.returncode == 0
    assert b"bytes were already there" in output
    original = (lab / "files" / "test.bin").read_bytes()
    assert (tmp_path / "test.bin").read_bytes() == original
    assert os.listdir(tmp_path) == ["test.bin"]
