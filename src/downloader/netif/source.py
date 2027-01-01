"""What the rest of the program needs from the operating system.

Only files ending in _linux.py know how Linux provides it.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from aiohttp import SocketFactoryType

from downloader.netif.models import NetworkInterface

# An IPv4 address and a port.
type SocketAddress = tuple[str, int]


class SystemCommandError(Exception):
    """A system tool is missing, failed or gave output we cannot read."""


class UnsupportedKernelError(Exception):
    """This kernel cannot bind a socket to an interface without root."""


class NetworkSource(Protocol):
    async def list_interfaces(self) -> list[NetworkInterface]: ...


class DnsServerSource(Protocol):
    async def servers_for(self, interface: NetworkInterface) -> Sequence[str]: ...


class SocketBinder(Protocol):
    def check_support(self) -> None:
        """Raise UnsupportedKernelError if binding cannot work."""

    def socket_factory(self, interface_name: str) -> SocketFactoryType: ...


class Diagnoser(Protocol):
    async def explain(self, interface: NetworkInterface) -> str | None:
        """Say why a visible network carries no traffic, if we can tell."""


@dataclass(frozen=True, slots=True)
class Platform:
    network_source: NetworkSource
    dns_source: DnsServerSource
    binder: SocketBinder
    diagnoser: Diagnoser
    # Addresses that always accept a connection if the internet works.
    landmarks: Sequence[SocketAddress] = ()
