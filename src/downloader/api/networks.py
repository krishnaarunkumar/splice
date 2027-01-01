"""The networks for the dashboard: what is connected, and what each one has used."""

from dataclasses import dataclass
from datetime import datetime

from downloader.netif.models import NetworkInterface, NetworkReport
from downloader.netif.source import Platform
from downloader.netif.watcher import NetworkMonitor
from downloader.store.downloads import DownloadStore
from downloader.store.models import NetworkRecord, Seat


@dataclass(frozen=True, slots=True)
class NetworkView:
    record: NetworkRecord
    # None if it is not connected now.
    report: NetworkReport | None
    used_today: int
    # How a new download would show it now. None if it is not connected.
    seat: Seat | None


class NetworkWatch:
    """Knows the networks for as long as run() is running."""

    def __init__(
        self, platform: Platform, store: DownloadStore, check_url: str
    ) -> None:
        self._monitor = NetworkMonitor(platform, check_url)
        self._store = store
        # So that looking at the networks does not write to the disk each time.
        self._numbers: dict[NetworkInterface, int] = {}

    async def run(self) -> None:
        await self._monitor.run()

    async def wait_for_first_look(self) -> None:
        await self._monitor.updated.wait()

    async def views(self) -> list[NetworkView]:
        """The connected ones first, then those that were used before.

        Two connected networks that cannot be told apart have the same number.
        """
        reports = self._monitor.reports()
        numbers = [await self._number_of(report.interface) for report in reports]
        records = await self._store.networks.all()
        # The local date, because data limits follow the user's calendar.
        used = await self._store.used_on(datetime.now().astimezone().date())
        seats = await self._store.networks.expected_seats(numbers)
        connected: list[tuple[int, NetworkReport | None]] = list(
            zip(numbers, reports, strict=True)
        )
        others = [(number, None) for number in records if number not in numbers]
        return [
            NetworkView(records[number], report, used.get(number, 0), seats.get(number))
            for number, report in connected + others
        ]

    async def _number_of(self, interface: NetworkInterface) -> int:
        if interface not in self._numbers:
            record = await self._store.networks.remember(interface)
            self._numbers[interface] = record.id
        return self._numbers[interface]
