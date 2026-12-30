"""Let networks join and leave while pieces are being downloaded."""

import asyncio
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence

from downloader.engine.address import AddressBook
from downloader.engine.member import Member, NetworkStatus
from downloader.engine.models import DownloadError, FileVersion
from downloader.engine.network import NetworkDownload, PieceJob
from downloader.engine.reply import parse_retry_after
from downloader.netif.models import NetworkInterface
from downloader.netif.source import Platform, SystemCommandError
from downloader.netif.watcher import find_changes
from downloader.probe.checker import check_network
from downloader.probe.models import Outcome, Reply, Retry


class Supervisor:
    def __init__(
        self,
        platform: Platform,
        url: str,
        expected: FileVersion,
        job: PieceJob,
        members: dict[str, Member],
        first_replies: Mapping[str, Reply],
        set_waiting: Callable[[bool], Awaitable[None]],
        on_downgrade: Callable[[], None],
    ) -> None:
        self._platform = platform
        self._url = url
        self._expected = expected
        self._job = job
        self._members = members
        # The link check just asked these networks, so do not ask them again.
        self._first_replies = dict(first_replies)
        # Told whether the download has to wait for a network.
        self._set_waiting = set_waiting
        self._on_downgrade = on_downgrade
        self._connected: dict[str, NetworkInterface] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._last_joined = time.monotonic()

    async def run(self) -> None:
        """Return when every piece is on disk."""
        async with asyncio.TaskGroup() as group:
            watching = group.create_task(self._watch(group))
            await self._job.board.finished.wait()
            watching.cancel()
            for task in self._tasks.values():
                task.cancel()

    async def _watch(self, group: asyncio.TaskGroup) -> None:
        while True:
            try:
                found = await self._platform.network_source.list_interfaces()
            except SystemCommandError:
                # Running downloads do not need the list. Look again next time.
                found = list(self._connected.values())
            self._apply(found, group)
            self._stop_if_hopeless()
            await self._report_waiting()
            await asyncio.sleep(self._job.limits.poll_seconds)

    def _apply(
        self, found: Sequence[NetworkInterface], group: asyncio.TaskGroup
    ) -> None:
        changes = find_changes(self._connected, found)
        for interface in changes.removed:
            del self._connected[interface.name]
            self._tasks[interface.name].cancel()
            member = self._members[interface.name]
            member.leave()
            member.status, member.note = NetworkStatus.DISCONNECTED, None
        for interface in changes.added:
            name = interface.name
            self._connected[name] = interface
            member = self._members.setdefault(name, Member(name, interface.type))
            member.refused = False
            member.status, member.note = NetworkStatus.CHECKING, None
            self._tasks[name] = group.create_task(
                self._serve(
                    interface,
                    member,
                    self._first_replies.pop(name, None),
                    self._tasks.get(name),
                )
            )

    async def _serve(
        self,
        interface: NetworkInterface,
        member: Member,
        reply: Reply | None,
        previous: asyncio.Task[None] | None,
    ) -> None:
        """Keep one connected network busy, and try again after it had to stop."""
        if previous is not None:
            # The same network with a new address. Let its old workers end first.
            await asyncio.wait({previous})
        limits = self._job.limits
        while True:
            if reply is None:
                member.status = NetworkStatus.CHECKING
                check = await check_network(
                    self._platform,
                    interface,
                    self._url,
                    limits.link_check,
                    lambda retry: self._show_retry(member, retry),
                )
                reply, member.note = check.reply, None
            if self._may_join(member, reply):
                await self._download(interface, member, reply)
            if member.refused:
                return
            reply = None
            pause = member.paused_until - time.monotonic()
            await asyncio.sleep(max(limits.recheck_seconds, pause))

    def _show_retry(self, member: Member, retry: Retry) -> None:
        member.note = retry.note

    def _may_join(self, member: Member, reply: Reply) -> bool:
        if reply.downgraded:
            self._on_downgrade()
        if reply.outcome is Outcome.RANGES:
            # The link check really read one byte.
            member.stats.add_check(1)
        if reply.outcome in (Outcome.ACCESS_DENIED, Outcome.NOT_FOUND):
            member.refuse(reply.message)
            return False
        if wait := parse_retry_after(reply.retry_after):
            member.pause(wait)
        if reply.outcome is not Outcome.RANGES or not (reply.file and reply.file.size):
            member.status, member.note = NetworkStatus.STOPPED, reply.message
            return False
        difference = self._expected.difference(FileVersion.of(reply.file))
        if difference:
            member.refuse(f"It gets another version of the file: {difference}")
            return False
        return True

    async def _download(
        self, interface: NetworkInterface, member: Member, reply: Reply
    ) -> None:
        addresses = AddressBook(
            self._url,
            reply.final_url or self._url,
            self._expected,
            self._job.limits,
            self._on_downgrade,
        )
        await NetworkDownload(
            self._platform, interface, member, self._job, addresses, self._expected
        ).run()

    async def _report_waiting(self) -> None:
        if not self._connected:
            await self._set_waiting(True)
        elif any(self._members[name].joined for name in self._connected):
            await self._set_waiting(False)

    def _stop_if_hopeless(self) -> None:
        now = time.monotonic()
        if not self._connected:
            # Waiting for a cable or a phone costs nothing, so there is no limit.
            self._last_joined = now
            return
        connected = [self._members[name] for name in self._connected]
        # A server that asked us to wait is not a lost network.
        if any(member.joined or member.is_paused() for member in connected):
            self._last_joined = now
            return
        notes = {member.note for member in connected if member.note}
        reasons = "".join(f" {note}." for note in sorted(notes))
        if all(member.refused for member in connected):
            raise DownloadError(
                f"No connected network may download this file any more.{reasons}"
            )
        if now - self._last_joined > self._job.limits.no_network_seconds:
            raise DownloadError(
                f"No network has worked for {self._job.limits.no_network_seconds:g} "
                f"seconds, so the download was stopped.{reasons}"
            )
