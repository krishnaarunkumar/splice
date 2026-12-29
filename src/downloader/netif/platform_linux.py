"""Put the Linux parts together."""

from downloader.netif.binding_linux import LinuxSocketBinder
from downloader.netif.diagnose_linux import LinuxDiagnoser
from downloader.netif.dns_linux import LinuxDnsServers
from downloader.netif.source import Platform
from downloader.netif.source_linux import LinuxNetworkSource


def linux_platform(*, include_virtual: bool = False) -> Platform:
    return Platform(
        network_source=LinuxNetworkSource(include_virtual=include_virtual),
        dns_source=LinuxDnsServers(),
        binder=LinuxSocketBinder(),
        diagnoser=LinuxDiagnoser(),
    )
