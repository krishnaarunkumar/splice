"""Remember phones, Wi-Fis and adapters, and the daily limit of each one."""

import sqlite3
from collections import Counter
from collections.abc import Container, Iterable, Mapping
from itertools import count

from downloader.engine.models import ErrorCode
from downloader.netif.models import NetworkIdentity, NetworkInterface, NetworkType
from downloader.store.database import Database
from downloader.store.migrations import StoreError, transaction
from downloader.store.models import COLORS, NetworkRecord, Seat


def _record(row: sqlite3.Row) -> NetworkRecord:
    return NetworkRecord(
        row["id"],
        NetworkIdentity(row["key"], row["label"], bool(row["recognised"])),
        row["name"],
        NetworkType(row["type"]),
        row["daily_limit"],
    )


def _seats(connection: sqlite3.Connection, download_id: int) -> dict[int, Seat]:
    rows = connection.execute(
        "SELECT * FROM seats WHERE download_id = ? ORDER BY number", (download_id,)
    )
    return {row["network_id"]: Seat(row["number"], row["look"]) for row in rows}


def choose_look(
    wanted: int | None, taken: Container[int], others: Mapping[int, int]
) -> int:
    """The look that a network had before, or the best one that is still free.

    `taken` are those of the same download. `others` says how many networks outside
    of it had each look last. They may join later, so theirs are avoided.
    """
    if wanted is not None and wanted not in taken:
        return wanted
    plain = [look for look in range(COLORS) if look not in taken]
    if plain:
        return min(plain, key=lambda look: others.get(look, 0))
    return next(look for look in count(COLORS) if look not in taken)


def _last_looks(connection: sqlite3.Connection) -> dict[int, int | None]:
    rows = connection.execute("SELECT id, look FROM networks")
    return {row["id"]: row["look"] for row in rows}


def _next_seat(
    network: int, seats: Mapping[int, Seat], last: Mapping[int, int | None]
) -> Seat:
    """The seat beside those that are taken. `last` is the last look of each network."""
    others = Counter(
        look for other, look in last.items() if other != network and look is not None
    )
    look = choose_look(last[network], {seat.look for seat in seats.values()}, others)
    return Seat(len(seats) + 1, look)


def _keeps(seat: Seat, wanted: int | None) -> bool:
    """One that only got a pattern, because all colours were taken, keeps its own."""
    return wanted is None or seat.pattern == 0


def _give_seat(connection: sqlite3.Connection, download_id: int, network: int) -> Seat:
    seats = _seats(connection, download_id)
    if network in seats:
        return seats[network]
    last = _last_looks(connection)
    seat = _next_seat(network, seats, last)
    connection.execute(
        "INSERT INTO seats (download_id, network_id, number, look) VALUES (?, ?, ?, ?)",
        (download_id, network, seat.number, seat.look),
    )
    if _keeps(seat, last[network]):
        connection.execute(
            "UPDATE networks SET look = ? WHERE id = ?", (seat.look, network)
        )
    return seat


class NetworkStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    async def remember(self, interface: NetworkInterface) -> NetworkRecord:
        """Give a new network a number, or find the one that it already has."""
        identity = interface.identity

        def work(connection: sqlite3.Connection) -> NetworkRecord:
            with transaction(connection):
                row = connection.execute(
                    "INSERT INTO networks (key, label, recognised, name, type)"
                    " VALUES (?, ?, ?, ?, ?)"
                    " ON CONFLICT (key) DO UPDATE SET label = excluded.label,"
                    " name = excluded.name, type = excluded.type"
                    " RETURNING *",
                    (
                        identity.key,
                        identity.label,
                        identity.recognised,
                        interface.name,
                        interface.type.value,
                    ),
                ).fetchone()
                return _record(row)

        return await self._database.run(work)

    async def all(self) -> Mapping[int, NetworkRecord]:
        def work(connection: sqlite3.Connection) -> dict[int, NetworkRecord]:
            rows = connection.execute("SELECT * FROM networks ORDER BY id")
            return {row["id"]: _record(row) for row in rows}

        return await self._database.run(work)

    async def join(self, download_id: int, networks: Iterable[int]) -> dict[int, Seat]:
        """Give each network its seat in a download, or find the one that it has.

        If two want the same colour, the one that Splice has known longer keeps it.
        """
        wanted = sorted(set(networks))

        def work(connection: sqlite3.Connection) -> dict[int, Seat]:
            with transaction(connection):
                return {
                    network: _give_seat(connection, download_id, network)
                    for network in wanted
                }

        return await self._database.run(work)

    async def seats(self, download_id: int) -> dict[int, Seat]:
        """By the number of the network, in the order in which they joined."""
        return await self._database.run(lambda c: _seats(c, download_id))

    async def expected_seats(self, networks: Iterable[int]) -> dict[int, Seat]:
        """What join() would give them in a new download now. Changes nothing."""
        wanted = sorted(set(networks))

        def work(connection: sqlite3.Connection) -> dict[int, Seat]:
            last = _last_looks(connection)
            seats: dict[int, Seat] = {}
            for network in wanted:
                seat = _next_seat(network, seats, last)
                if _keeps(seat, last[network]):
                    last[network] = seat.look
                seats[network] = seat
            return seats

        return await self._database.run(work)

    async def set_daily_limit(self, network_id: int, limit: int | None) -> None:
        """None means no limit."""
        if limit is not None and limit <= 0:
            raise ValueError("a limit has to be more than 0 bytes")

        def work(connection: sqlite3.Connection) -> None:
            with transaction(connection):
                changed = connection.execute(
                    "UPDATE networks SET daily_limit = ? WHERE id = ?",
                    (limit, network_id),
                ).rowcount
                if not changed:
                    raise StoreError(
                        f"There is no network with the ID {network_id}.",
                        ErrorCode.NOT_FOUND,
                    )

        await self._database.run(work)
