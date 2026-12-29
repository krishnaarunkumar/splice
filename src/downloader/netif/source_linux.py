"""List the usable networks on Linux."""

import asyncio
from collections.abc import Iterable, Mapping
from pathlib import Path

from downloader.netif.commands_linux import run_json_command
from downloader.netif.interface_type_linux import detect_type
from downloader.netif.models import NetworkInterface, NetworkType
from downloader.netif.routes_linux import DefaultRoute, read_default_routes

CLASS_NET = Path("/sys/class/net")


def parse_addresses(data: Iterable[Mapping[str, object]]) -> dict[str, list[str]]:
    """Turn `ip -j -4 addr show up` into global IPv4 addresses per interface."""
    addresses: dict[str, list[str]] = {}
    for link in data:
        name = link.get("ifname")
        entries = link.get("addr_info")
        if not isinstance(name, str) or not isinstance(entries, list):
            continue
        found = [
            entry["local"]
            for entry in entries
            # Host scope is loopback; link scope cannot reach the internet.
            if entry.get("scope") == "global" and "local" in entry
        ]
        if found:
            addresses[name] = found
    return addresses


def choose_ip(addresses: list[str], route: DefaultRoute) -> str:
    if route.preferred_ip in addresses:
        return route.preferred_ip
    return addresses[0]


class LinuxNetworkSource:
    def __init__(
        self, *, include_virtual: bool = False, class_net: Path = CLASS_NET
    ) -> None:
        self._include_virtual = include_virtual
        self._class_net = class_net

    async def list_interfaces(self) -> list[NetworkInterface]:
        addresses = parse_addresses(
            await run_json_command("ip", "-j", "-4", "addr", "show", "up")
        )
        routes = await read_default_routes()
        return await asyncio.to_thread(self._combine, addresses, routes)

    def _combine(
        self, addresses: dict[str, list[str]], routes: list[DefaultRoute]
    ) -> list[NetworkInterface]:
        found: dict[str, NetworkInterface] = {}
        for route in routes:
            name = route.interface_name
            # Routes come best first, so a later one for the same name loses.
            if name in found or name not in addresses:
                continue
            network_type = detect_type(self._class_net, name)
            if network_type is NetworkType.VIRTUAL and not self._include_virtual:
                continue
            found[name] = NetworkInterface(
                name, choose_ip(addresses[name], route), route.gateway, network_type
            )
        return list(found.values())
