"""Stand-ins for the parts that read the operating system."""

from collections.abc import Sequence

from downloader.netif.binding_linux import LinuxSocketBinder
from downloader.netif.models import NetworkInterface, NetworkType
from downloader.netif.source import Platform

LOOPBACK = NetworkInterface("lo", "127.0.0.1", None, NetworkType.VIRTUAL)


class FakeNetworks:
    def __init__(self, *interfaces: NetworkInterface) -> None:
        self.interfaces = list(interfaces)

    async def list_interfaces(self) -> list[NetworkInterface]:
        return list(self.interfaces)


class NoDnsServers:
    async def servers_for(self, interface: NetworkInterface) -> Sequence[str]:
        return []


class FixedDiagnoser:
    def __init__(self, explanation: str | None = None) -> None:
        self._explanation = explanation

    async def explain(self, interface: NetworkInterface) -> str | None:
        return self._explanation


def fake_platform(
    networks: FakeNetworks, explanation: str | None = None, kernel: str = "6.1"
) -> Platform:
    return Platform(
        network_source=networks,
        dns_source=NoDnsServers(),
        binder=LinuxSocketBinder(kernel),
        diagnoser=FixedDiagnoser(explanation),
    )
