"""Reading the output of ip, resolvectl and nmcli."""

import dataclasses
import json
import sys
from pathlib import Path

import pytest

from downloader.netif import dns_linux, source_linux, wifi_linux
from downloader.netif.commands_linux import run_command, run_json_command
from downloader.netif.dns_linux import LinuxDnsServers, parse_nmcli, parse_resolvectl
from downloader.netif.models import NetworkIdentity, NetworkInterface, NetworkType
from downloader.netif.routes_linux import DefaultRoute, parse_default_routes
from downloader.netif.source import SystemCommandError
from downloader.netif.source_linux import LinuxNetworkSource, parse_addresses

ADDRESSES = json.loads("""[
  {"ifname": "lo", "addr_info": [
    {"family": "inet", "local": "127.0.0.1", "scope": "host"}]},
  {"ifname": "wlan0", "addr_info": [
    {"family": "inet", "local": "10.0.0.5", "scope": "global"},
    {"family": "inet", "local": "10.0.0.6", "scope": "global"}]},
  {"ifname": "eno1", "addr_info": [
    {"family": "inet", "local": "169.254.3.4", "scope": "link"}]},
  {"ifname": "docker0", "addr_info": [
    {"family": "inet", "local": "172.17.0.1", "scope": "global"}]}
]""")
ROUTES = json.loads("""[
  {"dst": "default", "gateway": "192.168.42.129", "dev": "usb0", "metric": 700,
   "flags": []},
  {"dst": "default", "gateway": "10.0.0.1", "dev": "wlan0", "prefsrc": "10.0.0.6",
   "metric": 600, "flags": []},
  {"dst": "default", "gateway": "10.9.9.9", "dev": "eno1", "metric": 100,
   "flags": ["linkdown"]}
]""")
RESOLVECTL = json.loads("""[
  {"servers": null},
  {"ifname": "eno1", "servers": null},
  {"ifname": "wlan0", "servers": [
    {"addressString": "127.0.0.53", "family": 2},
    {"addressString": "10.0.0.1", "family": 2},
    {"addressString": "2001:db8::1", "family": 10}]}
]""")
WIFI = NetworkInterface("wlan0", "10.0.0.6", "10.0.0.1", NetworkType.WIFI)


def test_addresses_keep_only_global_ones() -> None:
    assert parse_addresses(ADDRESSES) == {
        "wlan0": ["10.0.0.5", "10.0.0.6"],
        "docker0": ["172.17.0.1"],
    }


def test_routes_are_sorted_and_skip_dead_links() -> None:
    assert parse_default_routes(ROUTES) == [
        DefaultRoute("wlan0", "10.0.0.1", "10.0.0.6", 600),
        DefaultRoute("usb0", "192.168.42.129", None, 700),
    ]


def test_multipath_route_gives_every_interface() -> None:
    hops = [{"gateway": "10.0.0.1", "dev": "a"}, {"dev": "b", "flags": []}]
    routes = parse_default_routes([{"dst": "default", "nexthops": hops}])
    assert [(route.interface_name, route.gateway) for route in routes] == [
        ("a", "10.0.0.1"),
        ("b", None),
    ]


async def test_source_lists_only_real_networks_with_a_route(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    async def addresses(*_: str) -> list[dict[str, object]]:
        return list(ADDRESSES)

    async def routes() -> list[DefaultRoute]:
        docker = DefaultRoute("docker0", "172.17.0.9", None, 0)
        return [docker, *parse_default_routes(ROUTES)]

    async def ssid(_: str) -> str | None:
        return "Home"

    monkeypatch.setattr(source_linux, "run_json_command", addresses)
    monkeypatch.setattr(source_linux, "read_default_routes", routes)
    monkeypatch.setattr(wifi_linux, "read_ssid", ssid)
    (tmp_path / "wlan0" / "wireless").mkdir(parents=True)
    docker = tmp_path / "devices" / "virtual" / "net" / "docker0"
    docker.mkdir(parents=True)
    (tmp_path / "docker0").symlink_to(docker)

    assert await LinuxNetworkSource(class_net=tmp_path).list_interfaces() == [
        dataclasses.replace(WIFI, known_as=NetworkIdentity("wifi:Home", "Home"))
    ]


def test_resolvectl_servers_belong_to_the_interface() -> None:
    assert parse_resolvectl(RESOLVECTL, "wlan0") == ["10.0.0.1"]
    assert parse_resolvectl(RESOLVECTL, "eno1") == []
    assert parse_resolvectl(RESOLVECTL, "usb0") == []


def test_nmcli_servers() -> None:
    assert parse_nmcli("10.0.0.1 | 127.0.0.53 | 9.9.9.9\n") == ["10.0.0.1", "9.9.9.9"]
    assert parse_nmcli("\n") == []


async def test_dns_falls_back_to_nmcli_then_gateway(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fail(*_: str) -> list[dict[str, object]]:
        raise SystemCommandError("not running")

    async def nmcli(*_: str) -> str:
        return "9.9.9.9"

    async def nmcli_empty(*_: str) -> str:
        return "\n"

    monkeypatch.setattr(dns_linux, "run_json_command", fail)
    monkeypatch.setattr(dns_linux, "run_command", nmcli)
    assert await LinuxDnsServers().servers_for(WIFI) == ["9.9.9.9"]
    monkeypatch.setattr(dns_linux, "run_command", nmcli_empty)
    assert await LinuxDnsServers().servers_for(WIFI) == ["10.0.0.1"]


async def test_command_problems_are_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(SystemCommandError, match="cannot run"):
        await run_command("splice-no-such-tool")
    with pytest.raises(SystemCommandError, match="failed: oops"):
        await run_command(sys.executable, "-c", "import sys; sys.exit('oops')")
    with pytest.raises(SystemCommandError, match="invalid JSON"):
        await run_json_command("echo", "{")
    monkeypatch.setattr("downloader.netif.commands_linux.COMMAND_TIMEOUT_SECONDS", 0.05)
    with pytest.raises(SystemCommandError, match="in time"):
        await run_command("sleep", "30")
