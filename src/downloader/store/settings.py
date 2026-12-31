"""Settings of the whole program, as names and short texts."""

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from downloader.engine.models import MOST_CONNECTIONS
from downloader.store.database import Database
from downloader.store.migrations import transaction

MOST_RUNNING = 20


def default_folder() -> Path:
    downloads = Path.home() / "Downloads"
    return downloads if downloads.is_dir() else Path.home()


@dataclass(frozen=True, slots=True)
class Settings:
    """Raises ValueError for a value that makes no sense."""

    # The defaults for new downloads.
    folder: Path = field(default_factory=default_folder)
    connections: int = 2
    # How many downloads run at once. The others wait.
    max_running: int = 3

    def __post_init__(self) -> None:
        if not self.folder.is_absolute():
            raise ValueError("folder: use a full path")
        if not 1 <= self.connections <= MOST_CONNECTIONS:
            raise ValueError(f"connections: use a number from 1 to {MOST_CONNECTIONS}")
        if not 1 <= self.max_running <= MOST_RUNNING:
            raise ValueError(f"max_running: use a number from 1 to {MOST_RUNNING}")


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

    async def load(self) -> Settings:
        """The defaults, as long as the user changed nothing."""
        saved = await self.get("settings")
        if saved is None:
            return Settings()
        values = json.loads(saved)
        return Settings(
            Path(values["folder"]), values["connections"], values["max_running"]
        )

    async def save(self, settings: Settings) -> None:
        # One row, so that all of them change together. JSON also keeps folder names
        # that are not valid text.
        values = {
            "folder": str(settings.folder),
            "connections": settings.connections,
            "max_running": settings.max_running,
        }
        await self.set("settings", json.dumps(values))
