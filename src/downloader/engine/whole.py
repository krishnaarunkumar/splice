"""Download a file in one go, for servers that cannot send parts of it."""

import asyncio
import random
from collections.abc import Callable, Sequence

import aiohttp

from downloader.engine.address import NetworkRefusedError
from downloader.engine.checkpoint import Checkpoint
from downloader.engine.fetch import BodyReader, explained_errors, open_reply
from downloader.engine.member import Member, NetworkStatus, backoff
from downloader.engine.models import DownloadError, FileVersion, Limits
from downloader.engine.reply import (
    FailureKind,
    RequestFailedError,
    check_whole_reply,
    parse_retry_after,
)
from downloader.engine.storage import PartFile, set_size, write_at
from downloader.engine.tasks import finish_first
from downloader.netif.models import NetworkInterface
from downloader.netif.session import open_session
from downloader.netif.source import Platform, SystemCommandError
from downloader.probe.headers import looks_like_html_file
from downloader.probe.models import NetworkCheck, Outcome
from downloader.probe.request import Trace, request_link

# Collected before each write, so that a fast download needs fewer threads.
_WRITE_SIZE = 1024 * 1024
_REFUSED = {Outcome.ACCESS_DENIED, Outcome.NOT_FOUND, Outcome.WEB_PAGE}


class WholeDownload:
    """One connection over one network. A failure means starting again."""

    def __init__(
        self,
        platform: Platform,
        url: str,
        checks: Sequence[NetworkCheck],
        members: dict[str, Member],
        part: PartFile,
        checkpoint: Checkpoint,
        limits: Limits,
        on_downgrade: Callable[[], None],
    ) -> None:
        self._platform = platform
        self._url = url
        self._checks = checks
        self._members = members
        self._part = part
        self._checkpoint = checkpoint
        self._limits = limits
        self._on_downgrade = on_downgrade
        self.done_bytes = 0

    async def run(self) -> None:
        """Networks are tried in order. Linux lists the preferred one first."""
        reason = "The network was disconnected"
        for check in self._checks:
            member = self._members[check.interface_name]
            member.status = NetworkStatus.DOWNLOADING
            member.join()
            try:
                await self._use_network(check, member)
                # The whole file counts as one piece.
                self._checkpoint.add(member.name, self.done_bytes)
                return
            except NetworkRefusedError as error:
                reason = str(error)
                member.refuse(reason)
            except RequestFailedError as error:
                reason = error.message
                member.status, member.note = NetworkStatus.STOPPED, reason
            finally:
                member.leave()
        raise DownloadError(f"The download failed on every network. {reason}.")

    async def _use_network(self, check: NetworkCheck, member: Member) -> None:
        file = check.reply.file
        expected = FileVersion.of(file) if file else FileVersion(None, None, None)
        url: str | None = check.reply.final_url
        for failures in range(1, self._limits.network_failures + 1):
            interface = await self._find(member.name)
            try:
                with explained_errors():
                    await self._try_once(interface, member, url, expected)
                return
            except RequestFailedError as failure:
                member.note = failure.message
                if failures == self._limits.network_failures:
                    raise
                wait = backoff(failures, self._limits, random.uniform(0.75, 1.25))
                await asyncio.sleep(failure.retry_after or wait)
            # The address may have been temporary, so follow the link again.
            url = None

    async def _find(self, name: str) -> NetworkInterface:
        try:
            for interface in await self._platform.network_source.list_interfaces():
                if interface.name == name:
                    return interface
        except SystemCommandError:
            pass
        raise RequestFailedError(
            FailureKind.NO_CONNECTION, "The network was disconnected"
        )

    async def _try_once(
        self,
        interface: NetworkInterface,
        member: Member,
        url: str | None,
        expected: FileVersion,
    ) -> None:
        try:
            servers = await self._platform.dns_source.servers_for(interface)
        except SystemCommandError:
            raise RequestFailedError(
                FailureKind.NO_CONNECTION, "The network could not be used"
            ) from None
        async with open_session(
            interface.name, servers, self._platform.binder
        ) as session:
            if url is None:
                url = await self._renew(session)
            await self._receive(session, url, member, expected)

    async def _renew(self, session: aiohttp.ClientSession) -> str:
        async with asyncio.timeout(self._limits.check_seconds):
            reply = await request_link(session, Trace(self._url))
        if reply.downgraded:
            self._on_downgrade()
        if reply.outcome in _REFUSED:
            raise NetworkRefusedError(reply.message)
        if reply.file is None or reply.final_url is None:
            wait = parse_retry_after(reply.retry_after)
            raise RequestFailedError(FailureKind.NO_CONNECTION, reply.message, wait)
        return reply.final_url

    async def _receive(
        self,
        session: aiohttp.ClientSession,
        url: str,
        member: Member,
        expected: FileVersion,
    ) -> None:
        self.done_bytes = 0
        await finish_first(
            asyncio.create_task(asyncio.to_thread(set_size, self._part, 0))
        )
        waiting = bytearray()
        async with (
            asyncio.timeout(self._limits.stall_seconds) as timer,
            open_reply(session, url, {}) as response,
        ):
            html = looks_like_html_file(self._url)
            size = check_whole_reply(response, expected, html=html)
            reader = BodyReader(response, timer, self._limits, member.stats.add_bytes)
            while chunk := await reader.read():
                waiting += chunk
                if len(waiting) >= _WRITE_SIZE:
                    # A slow disk is not a stalled connection.
                    timer.reschedule(None)
                    await self._write(waiting)
                    waiting = bytearray()
                    now = asyncio.get_running_loop().time()
                    timer.reschedule(now + self._limits.stall_seconds)
        await self._write(waiting)
        if size is not None and self.done_bytes != size:
            raise RequestFailedError(
                FailureKind.BAD_REPLY, "The server sent a wrong number of bytes"
            )

    async def _write(self, data: bytearray) -> None:
        await finish_first(
            asyncio.create_task(
                asyncio.to_thread(write_at, self._part, data, self.done_bytes)
            )
        )
        self.done_bytes += len(data)
