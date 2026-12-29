"""Tests on three simulated networks. Run them with `make lab-test`."""

import asyncio
import os
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

import pytest

from downloader.netif.models import NetworkInterface, Reachability
from downloader.netif.platform_linux import linux_platform
from downloader.netif.reachability import check_internet
from downloader.netif.session import open_session
from downloader.netif.watcher import NetworkMonitor
from downloader.probe.checker import check_link
from downloader.probe.models import LinkResult

pytestmark = pytest.mark.lab

SERVER = "http://203.0.113.10"
CHECK_URL = "http://files.lab.test/generate_204"
NAMES = ["fast", "medium", "slow"]

Control = Callable[[str, str], Awaitable[None]]


@pytest.fixture
def lab() -> Path:
    if "SPLICE_LAB" not in os.environ:
        pytest.fail("not in the lab; use: make lab-test")
    return Path(os.environ["SPLICE_LAB"])


@pytest.fixture
async def control(lab: Path) -> AsyncIterator[Control]:
    """Ask the lab to change a network, and undo it after the test."""
    opposite = {"unplug": "plug", "strict": "loose"}
    undo: list[tuple[str, str]] = []

    def send(action: str, name: str) -> None:
        (lab / "control").write_text(f"{action} {name}\n")
        assert (lab / "reply").read_text() == "ok\n"

    async def change(action: str, name: str) -> None:
        await asyncio.to_thread(send, action, name)
        if action in opposite:
            undo.append((opposite[action], name))
        else:
            undo.clear()

    yield change
    for action, name in undo:
        await asyncio.to_thread(send, action, name)


async def interfaces() -> dict[str, NetworkInterface]:
    source = linux_platform(include_virtual=True).network_source
    return {item.name: item for item in await source.list_interfaces()}


def received_bytes(name: str) -> int:
    counter = Path("/sys/class/net", name, "statistics/rx_bytes")
    return int(counter.read_text())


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
