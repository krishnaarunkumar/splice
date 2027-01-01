"""Put the Linux parts together."""

from collections.abc import Sequence

from downloader.netif.binding_linux import LinuxSocketBinder
from downloader.netif.diagnose_linux import LinuxDiagnoser
from downloader.netif.dns_linux import LinuxDnsServers
from downloader.netif.landmarks import PUBLIC_LANDMARKS
from downloader.netif.source import Platform, SocketAddress
from downloader.netif.source_linux import LinuxNetworkSource


def linux_platform(
    *,
    include_virtual: bool = False,
    landmarks: Sequence[SocketAddress] = PUBLIC_LANDMARKS,
) -> Platform:
    return Platform(
        network_source=LinuxNetworkSource(include_virtual=include_virtual),
        dns_source=LinuxDnsServers(),
        binder=LinuxSocketBinder(),
        diagnoser=LinuxDiagnoser(),
        landmarks=landmarks,
    )
