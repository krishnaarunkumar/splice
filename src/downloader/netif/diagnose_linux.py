"""Explain why a visible network carries no traffic. Never changes settings."""

import asyncio
from pathlib import Path

from downloader.netif.models import NetworkInterface
from downloader.netif.routes_linux import read_default_routes
from downloader.netif.source import SystemCommandError

IPV4_SETTINGS = Path("/proc/sys/net/ipv4/conf")
STRICT = 1


def effective_rp_filter(settings: Path, name: str) -> int:
    """Linux uses the higher of the "all" value and the interface's own value."""
    values = [
        int((settings / folder / "rp_filter").read_text()) for folder in ("all", name)
    ]
    return max(values)


def strict_filter_message(name: str) -> str:
    # sysctl uses "/" for a dot that is part of an interface name.
    key = f"net.ipv4.conf.{name.replace('.', '/')}.rp_filter"
    return (
        f"Reverse path filtering is strict on {name}, so Linux drops replies that "
        f"arrive there while another network is preferred. "
        f"To allow them until the next restart, run: sudo sysctl -w {key}=2"
    )


class LinuxDiagnoser:
    def __init__(self, settings: Path = IPV4_SETTINGS) -> None:
        self._settings = settings

    async def explain(self, interface: NetworkInterface) -> str | None:
        name = interface.name
        try:
            routes = await read_default_routes()
            rp_filter = await asyncio.to_thread(
                effective_rp_filter, self._settings, name
            )
        except SystemCommandError, OSError, ValueError:
            # The interface may be gone already. No guess is better than a wrong one.
            return None
        names = [route.interface_name for route in routes]
        if name not in names:
            return (
                f"{name} has no default route, so it cannot reach the internet. "
                f"Reconnect it, or check it with: ip route show default"
            )
        # Strict filtering accepts replies on the preferred network.
        if rp_filter == STRICT and names[0] != name:
            return strict_filter_message(name)
        return None
