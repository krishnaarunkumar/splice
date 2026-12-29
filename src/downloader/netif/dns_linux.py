"""Find the DNS servers that belong to one interface."""

from collections.abc import Iterable, Mapping, Sequence
from ipaddress import AddressValueError, IPv4Address

from downloader.netif.commands_linux import run_command, run_json_command
from downloader.netif.models import NetworkInterface
from downloader.netif.source import SystemCommandError


def usable_servers(candidates: Iterable[object]) -> list[str]:
    """Keep IPv4 servers that a socket bound to an interface can reach.

    Loopback servers such as 127.0.0.53 exist only on this computer.
    """
    servers: list[str] = []
    for candidate in candidates:
        try:
            address = IPv4Address(str(candidate))
        except AddressValueError:
            continue
        if not address.is_loopback and not address.is_unspecified:
            servers.append(str(address))
    return servers


def parse_resolvectl(data: Iterable[Mapping[str, object]], name: str) -> list[str]:
    for link in data:
        servers = link.get("servers")
        if link.get("ifname") == name and isinstance(servers, list):
            return usable_servers(server.get("addressString") for server in servers)
    return []


def parse_nmcli(output: str) -> list[str]:
    # nmcli separates several values with " | " on one line.
    return usable_servers(output.replace("|", " ").split())


async def _from_resolvectl(name: str) -> list[str]:
    data = await run_json_command("resolvectl", "--json=short", "dns")
    return parse_resolvectl(data, name)


async def _from_nmcli(name: str) -> list[str]:
    return parse_nmcli(
        await run_command("nmcli", "-g", "IP4.DNS", "device", "show", name)
    )


class LinuxDnsServers:
    async def servers_for(self, interface: NetworkInterface) -> Sequence[str]:
        for lookup in (_from_resolvectl, _from_nmcli):
            try:
                servers = await lookup(interface.name)
            except SystemCommandError:
                # Not every system runs both services, so try the next source.
                continue
            if servers:
                return servers
        # Phones and home routers normally answer DNS themselves.
        return usable_servers([interface.gateway])
