"""Remember phones, Wi-Fis and adapters, and the daily limit of each one."""

import sqlite3
from collections.abc import Mapping

from downloader.engine.models import ErrorCode
from downloader.netif.models import NetworkIdentity, NetworkInterface, NetworkType
from downloader.store.database import Database
from downloader.store.migrations import StoreError, transaction
from downloader.store.models import NetworkRecord


def _record(row: sqlite3.Row) -> NetworkRecord:
    return NetworkRecord(
        row["id"],
        NetworkIdentity(row["key"], row["label"], bool(row["recognised"])),
        row["name"],
        NetworkType(row["type"]),
        row["daily_limit"],
    )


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
