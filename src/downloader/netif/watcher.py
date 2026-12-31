"""Notice networks that appear, change or disappear."""

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from downloader.netif.models import (
    InternetStatus,
    NetworkInterface,
    NetworkReport,
    Reachability,
)
from downloader.netif.reachability import check_internet
from downloader.netif.source import Platform, SystemCommandError

POLL_SECONDS = 1.0
CHECK_SECONDS = 30.0


@dataclass(frozen=True, slots=True)
class NetworkChanges:
    """A network whose details changed counts as removed and added again."""

    added: tuple[NetworkInterface, ...]
    removed: tuple[NetworkInterface, ...]


def find_changes(
    known: Mapping[str, NetworkInterface], found: Sequence[NetworkInterface]
) -> NetworkChanges:
    return NetworkChanges(
        added=tuple(item for item in found if known.get(item.name) != item),
        removed=tuple(item for item in known.values() if item not in found),
    )


class NetworkMonitor:
    """Keeps an up-to-date view of the networks while run() is running."""

    def __init__(
        self,
        platform: Platform,
        check_url: str,
        *,
        poll_seconds: float = POLL_SECONDS,
        check_seconds: float = CHECK_SECONDS,
    ) -> None:
        self._platform = platform
        self._check_url = check_url
        self._poll_seconds = poll_seconds
        self._check_seconds = check_seconds
        self._reports: dict[str, NetworkReport] = {}
        self._checks: dict[str, asyncio.Task[None]] = {}
        # Set after the first look and after every change. Readers clear it.
        self.updated = asyncio.Event()

    def reports(self) -> list[NetworkReport]:
        return list(self._reports.values())

    async def run(self) -> None:
        """Raises SystemCommandError only if already the first look fails."""
        async with asyncio.TaskGroup() as group:
            first_look = True
            while True:
                try:
                    found = await self._platform.network_source.list_interfaces()
                except SystemCommandError:
                    if first_look:
                        raise
                    # Running downloads must not end because of this. Keep the old
                    # view and look again.
                    await asyncio.sleep(self._poll_seconds)
                    continue
                changed = self._apply(found, group)
                if changed or first_look:
                    self.updated.set()
                first_look = False
                await asyncio.sleep(self._poll_seconds)

    def _apply(
        self, found: Sequence[NetworkInterface], group: asyncio.TaskGroup
    ) -> bool:
        known = {name: report.interface for name, report in self._reports.items()}
        changes = find_changes(known, found)
        for interface in changes.removed:
            self._checks.pop(interface.name).cancel()
            del self._reports[interface.name]
        for interface in changes.added:
            self._reports[interface.name] = NetworkReport(
                interface, InternetStatus(Reachability.CHECKING)
            )
            # A task of its own, so a slow check never delays the next look.
            self._checks[interface.name] = group.create_task(
                self._keep_checking(interface)
            )
        return bool(changes.added or changes.removed)

    async def _keep_checking(self, interface: NetworkInterface) -> None:
        while True:
            status = await check_internet(self._platform, interface, self._check_url)
            report = NetworkReport(interface, status)
            if self._reports[interface.name] != report:
                self._reports[interface.name] = report
                self.updated.set()
            await asyncio.sleep(self._check_seconds)
