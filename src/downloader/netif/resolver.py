"""Look up names through one interface only."""

import socket
from collections.abc import Sequence

import aiodns
from aiohttp.abc import AbstractResolver, ResolveResult

DNS_TIMEOUT_SECONDS = 2.0
DNS_TRIES = 2


class DnsLookupError(OSError):
    """The interface's own DNS servers gave no address."""


class NameNotFoundError(DnsLookupError):
    """A DNS server did answer: no server with an IPv4 address has this name."""


_NO_SUCH_NAME = {aiodns.error.ARES_ENOTFOUND, aiodns.error.ARES_ENODATA}


class InterfaceResolver(AbstractResolver):
    def __init__(self, interface_name: str, servers: Sequence[str]) -> None:
        # Without servers aiodns would quietly use the system's, which belong to
        # the default network. resolve() reports the missing servers instead.
        self._resolver = (
            aiodns.DNSResolver(
                nameservers=servers,
                local_dev=interface_name,
                timeout=DNS_TIMEOUT_SECONDS,
                tries=DNS_TRIES,
            )
            if servers
            else None
        )

    async def resolve(
        self,
        host: str,
        port: int = 0,
        family: socket.AddressFamily = socket.AF_INET,
    ) -> list[ResolveResult]:
        """Always IPv4: the sockets we create cannot use anything else."""
        if self._resolver is None:
            raise DnsLookupError("no DNS server is known for this network")
        try:
            answer = await self._resolver.getaddrinfo(
                host, family=socket.AF_INET, port=port, type=socket.SOCK_STREAM
            )
        except aiodns.error.DNSError as error:
            reason = str(error.args[-1]) if error.args else "lookup failed"
            if error.args and error.args[0] in _NO_SUCH_NAME:
                raise NameNotFoundError(reason) from error
            raise DnsLookupError(reason) from error
        return [
            ResolveResult(
                hostname=host,
                host=node.addr[0].decode("ascii"),
                port=port,
                family=socket.AF_INET,
                proto=0,
                flags=socket.AI_NUMERICHOST | socket.AI_NUMERICSERV,
            )
            for node in answer.nodes
        ]

    async def close(self) -> None:
        if self._resolver is not None:
            await self._resolver.close()
