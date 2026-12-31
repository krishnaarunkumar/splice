"""Watching for changes, the table and the `networks` command."""

import asyncio
import dataclasses
from pathlib import Path

import pytest
from fakes import LOOPBACK, FakeNetworks, fake_platform

from downloader import cli
from downloader.netif.command import run_networks, watch_networks
from downloader.netif.diagnose_linux import effective_rp_filter, strict_filter_message
from downloader.netif.models import (
    InternetStatus,
    NetworkInterface,
    NetworkReport,
    NetworkType,
    Reachability,
)
from downloader.netif.reachability import DEFAULT_CHECK_URL
from downloader.netif.source import Platform, SystemCommandError
from downloader.netif.table import NO_NETWORKS, format_table
from downloader.netif.watcher import NetworkMonitor, find_changes

WIFI = NetworkInterface("wlan0", "10.0.0.5", "10.0.0.1", NetworkType.WIFI)
PHONE = NetworkInterface("usb0", "192.168.42.7", None, NetworkType.USB_TETHER)
# Port 1 on this computer refuses connections, so checks fail at once.
REFUSED = "http://127.0.0.1:1/"


def test_no_changes() -> None:
    changes = find_changes({"wlan0": WIFI}, [WIFI])
    assert not changes.added
    assert not changes.removed


def test_added_and_removed() -> None:
    changes = find_changes({"wlan0": WIFI}, [PHONE])
    assert changes.added == (PHONE,)
    assert changes.removed == (WIFI,)


def test_new_address_counts_as_removed_and_added() -> None:
    moved = dataclasses.replace(WIFI, ip="10.0.0.9")
    changes = find_changes({"wlan0": WIFI}, [moved])
    assert changes.added == (moved,)
    assert changes.removed == (WIFI,)


async def wait_for_status(
    monitor: NetworkMonitor, expected: list[Reachability]
) -> None:
    while [report.status.reachability for report in monitor.reports()] != expected:
        await monitor.updated.wait()
        monitor.updated.clear()


async def test_monitor_follows_plugging_and_unplugging() -> None:
    networks = FakeNetworks()
    monitor = NetworkMonitor(fake_platform(networks), REFUSED, poll_seconds=0.01)
    async with asyncio.timeout(5), asyncio.TaskGroup() as group:
        running = group.create_task(monitor.run())
        await monitor.updated.wait()
        assert monitor.reports() == []
        networks.interfaces.append(LOOPBACK)
        await wait_for_status(monitor, [Reachability.OFFLINE])
        networks.interfaces.clear()
        await wait_for_status(monitor, [])
        running.cancel()


async def test_monitor_survives_a_failed_look() -> None:
    """Otherwise it would take every running download down with it."""

    class Flaky(FakeNetworks):
        broken = False

        async def list_interfaces(self) -> list[NetworkInterface]:
            if self.broken:
                raise SystemCommandError("ip did not answer in time")
            return await super().list_interfaces()

    networks = Flaky(LOOPBACK)
    monitor = NetworkMonitor(fake_platform(networks), REFUSED, poll_seconds=0.01)
    async with asyncio.timeout(5), asyncio.TaskGroup() as group:
        running = group.create_task(monitor.run())
        await wait_for_status(monitor, [Reachability.OFFLINE])
        networks.broken = True
        await asyncio.sleep(0.05)
        assert len(monitor.reports()) == 1
        networks.broken = False
        networks.interfaces.clear()
        await wait_for_status(monitor, [])
        running.cancel()


async def test_watch_prints_the_first_result(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.2):
            await watch_networks(fake_platform(FakeNetworks()), REFUSED)
    assert capsys.readouterr().out == f"{NO_NETWORKS}\n\n"


def test_table() -> None:
    reports = [
        NetworkReport(WIFI, InternetStatus(Reachability.ONLINE)),
        NetworkReport(PHONE, InternetStatus(Reachability.OFFLINE, "no answer in time")),
    ]
    assert format_table(reports).splitlines() == [
        "NAME   TYPE        IP            GATEWAY   INTERNET",
        "wlan0  Wi-Fi       10.0.0.5      10.0.0.1  online",
        "usb0   USB tether  192.168.42.7  -         offline",
        "",
        "usb0: no answer in time",
    ]


def test_no_networks_message(capsys: pytest.CaptureFixture[str]) -> None:
    assert run_networks(fake_platform(FakeNetworks()), REFUSED, watch=False) == 0
    assert capsys.readouterr().out == f"{NO_NETWORKS}\n"


def test_old_kernel_stops_the_command(capsys: pytest.CaptureFixture[str]) -> None:
    platform = fake_platform(FakeNetworks(WIFI), kernel="5.4.0")
    assert run_networks(platform, REFUSED, watch=False) == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert "Linux 5.7 or newer is needed" in output.err


@pytest.mark.parametrize("watch", [False, True])
def test_system_error_is_shown_plainly(
    capsys: pytest.CaptureFixture[str], watch: bool
) -> None:
    class BrokenNetworks(FakeNetworks):
        async def list_interfaces(self) -> list[NetworkInterface]:
            raise SystemCommandError("cannot run ip")

    assert run_networks(fake_platform(BrokenNetworks()), REFUSED, watch=watch) == 1
    assert capsys.readouterr().err == "splice: cannot run ip\n"


def test_cli_passes_the_options(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, bool]] = []

    def record(_: Platform, check_url: str, *, watch: bool) -> int:
        calls.append((check_url, watch))
        return 0

    monkeypatch.setattr(cli, "run_networks", record)
    assert cli.main(["networks", "--watch", "--check-url", "http://x/"]) == 0
    assert cli.main(["networks"]) == 0
    assert calls == [("http://x/", True), (DEFAULT_CHECK_URL, False)]


@pytest.mark.parametrize(
    ("everywhere", "own", "effective"), [(0, 2, 2), (1, 0, 1), (1, 2, 2), (0, 0, 0)]
)
def test_rp_filter_uses_the_higher_value(
    tmp_path: Path, everywhere: int, own: int, effective: int
) -> None:
    for folder, value in (("all", everywhere), ("usb0", own)):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "rp_filter").write_text(f"{value}\n")
    assert effective_rp_filter(tmp_path, "usb0") == effective


def test_filter_message_has_the_exact_command() -> None:
    message = strict_filter_message("eth0.5")
    assert message.endswith("sudo sysctl -w net.ipv4.conf.eth0/5.rp_filter=2")
