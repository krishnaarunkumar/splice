"""The address that one network downloads from. It may be a temporary one."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field

import aiohttp

from downloader.engine.models import FileVersion, Limits, RemoteFileChangedError
from downloader.engine.reply import FailureKind, RequestFailedError, parse_retry_after
from downloader.probe.models import Outcome, Reply
from downloader.probe.request import Trace, request_link

_REFUSED = {Outcome.ACCESS_DENIED, Outcome.NOT_FOUND, Outcome.WEB_PAGE}
_BUSY = {Outcome.TOO_MANY_REQUESTS, Outcome.SERVER_BUSY}


class NetworkRefusedError(Exception):
    """The original link does not give this network the file any more."""


@dataclass(eq=False, slots=True)
class Address:
    """Compared by identity: a renewal can give the same text again."""

    # Not in the repr, because it may hold a token.
    url: str = field(repr=False)
    # If it has delivered, a refusal means that it expired. If it has not, it may
    # never have been any good.
    has_worked: bool


class AddressBook:
    def __init__(
        self,
        original: str,
        current: str,
        expected: FileVersion,
        limits: Limits,
        on_downgrade: Callable[[], None],
    ) -> None:
        self._original = original
        self._expected = expected
        self._limits = limits
        # The new address may lead to http, although the first one did not.
        self._on_downgrade = on_downgrade
        # Held while asking the server, so that several workers whose address
        # expired together send one request instead of one each.
        self._lock = asyncio.Lock()
        self.current = Address(current, has_worked=True)

    async def renew(self, session: aiohttp.ClientSession, failed: Address) -> None:
        """Follow the original link again, unless another worker already did."""
        async with self._lock:
            if self.current is not failed:
                return
            reply = await self._ask(session)
            if reply.downgraded:
                self._on_downgrade()
            url = _usable_address(reply, self._expected)
            self.current = Address(url, has_worked=False)

    async def _ask(self, session: aiohttp.ClientSession) -> Reply:
        try:
            async with asyncio.timeout(self._limits.check_seconds):
                return await request_link(session, Trace(self._original))
        except TimeoutError:
            raise RequestFailedError(
                FailureKind.NO_CONNECTION, "No answer in time"
            ) from None


def _usable_address(reply: Reply, expected: FileVersion) -> str:
    if reply.outcome in _REFUSED:
        raise NetworkRefusedError(reply.message)
    if reply.outcome in _BUSY:
        raise RequestFailedError(
            FailureKind.BUSY, reply.message, parse_retry_after(reply.retry_after)
        )
    if reply.file is not None and (
        difference := expected.difference(FileVersion.of(reply.file))
    ):
        raise RemoteFileChangedError(difference)
    if reply.outcome is not Outcome.RANGES or reply.final_url is None:
        raise RequestFailedError(FailureKind.BAD_REPLY, reply.message)
    return reply.final_url
