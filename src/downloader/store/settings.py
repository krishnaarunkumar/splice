"""Settings of the whole program, as names and short texts."""

import sqlite3

from downloader.store.database import Database
from downloader.store.migrations import transaction


class SettingsStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    async def get(self, name: str) -> str | None:
        def work(connection: sqlite3.Connection) -> str | None:
            row = connection.execute(
                "SELECT value FROM settings WHERE name = ?", (name,)
            ).fetchone()
            return None if row is None else str(row["value"])

        return await self._database.run(work)

    async def set(self, name: str, value: str) -> None:
        def work(connection: sqlite3.Connection) -> None:
            with transaction(connection):
                connection.execute(
                    "INSERT INTO settings VALUES (?, ?)"
                    " ON CONFLICT DO UPDATE SET value = excluded.value",
                    (name, value),
                )

        await self._database.run(work)
