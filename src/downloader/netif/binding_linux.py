"""Tie sockets to one interface with SO_BINDTODEVICE."""

import platform
import re
import socket

from aiohttp import AddrInfoType, SocketFactoryType

from downloader.netif.source import UnsupportedKernelError

# Older kernels allow SO_BINDTODEVICE only for root.
MINIMUM_KERNEL = (5, 7)


def parse_kernel_version(release: str) -> tuple[int, int]:
    match = re.match(r"(\d+)\.(\d+)", release)
    if match is None:
        raise UnsupportedKernelError(f"Cannot read the kernel version: {release!r}")
    return int(match[1]), int(match[2])


class LinuxSocketBinder:
    def __init__(self, kernel_release: str | None = None) -> None:
        self._kernel_release = kernel_release or platform.release()

    def check_support(self) -> None:
        if parse_kernel_version(self._kernel_release) < MINIMUM_KERNEL:
            raise UnsupportedKernelError(
                f"Linux 5.7 or newer is needed to use several networks without "
                f"root. This computer runs {self._kernel_release}. "
                f"Please update the kernel."
            )

    def socket_factory(self, interface_name: str) -> SocketFactoryType:
        def create_socket(address: AddrInfoType) -> socket.socket:
            family, kind, protocol = address[:3]
            if family != socket.AF_INET:
                raise OSError("only IPv4 connections are supported")
            bound = socket.socket(family, kind, protocol)
            try:
                bound.setblocking(False)
                # Linux refuses a second bind without root, so bind exactly once.
                bound.setsockopt(
                    socket.SOL_SOCKET, socket.SO_BINDTODEVICE, interface_name.encode()
                )
            except BaseException:
                bound.close()
                raise
            return bound

        return create_socket
