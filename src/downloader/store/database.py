"""One SQLite connection that lives in one worker thread."""

import asyncio
import os
import sqlite3
import time
from collections.abc import AsyncIterator, Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path

from downloader.engine.tasks import finish_first
from downloader.store.migrations import StoreError, migrate

DATABASE_NAME = "splice.db"
# Another Splice process may be writing. Its transactions are short.
_BUSY_SECONDS = 10.0
_RETRY_SECONDS = 0.02


def default_state_folder() -> Path:
    """Where Linux programs keep data that should survive a restart."""
    chosen = Path(os.environ.get("XDG_STATE_HOME", ""))
    # The XDG rules say that a relative path must be ignored.
    base = chosen if chosen.is_absolute() else Path.home() / ".local" / "state"
    return base / "splice"


def _use_wal(connection: sqlite3.Connection) -> None:
    """Switch to the write-ahead log, which lets others read during a write.

    SQLite does not use its own timeout for this one change, so two programs that
    open a new database together would fail. Wait here instead.
    """
    give_up = time.monotonic() + _BUSY_SECONDS
    while True:
        try:
            connection.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError as error:
            busy = error.sqlite_errorcode & 0xFF == sqlite3.SQLITE_BUSY
            if not busy or time.monotonic() > give_up:
                raise
        time.sleep(_RETRY_SECONDS)


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Links can hold tokens. SQLite would create a file that others can read, and
    # gives its extra files the same permissions as this one.
    os.close(os.open(path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600))
    connection = sqlite3.connect(path, timeout=_BUSY_SECONDS, autocommit=True)
    try:
        connection.row_factory = sqlite3.Row
        _use_wal(connection)
        # A commit returns only after it is safely on disk.
        connection.execute("PRAGMA synchronous = FULL")
        connection.execute("PRAGMA foreign_keys = ON")
        # Overwrite what is deleted. Otherwise a removed link, perhaps with a token,
        # could still be read from the file.
        connection.execute("PRAGMA secure_delete = ON")
        migrate(connection)
    except BaseException:
        connection.close()
        raise
    return connection


class Database:
    """Create it with open_database()."""

    def __init__(self) -> None:
        # One thread, so calls run one after another and in order. SQLite itself
        # refuses the connection in any other thread.
        self._executor = ThreadPoolExecutor(1, thread_name_prefix="splice-database")
        self._connection: sqlite3.Connection | None = None

    async def open(self, path: Path) -> None:
        def connect() -> None:
            self._connection = _connect(path)

        await self._in_thread(connect)

    async def run[T](self, work: Callable[[sqlite3.Connection], T]) -> T:
        """Run work in the database thread. It is never left half waited for."""

        def with_connection() -> T:
            if self._connection is None:
                raise StoreError("The database is closed.")
            return work(self._connection)

        return await self._in_thread(with_connection)

    async def close(self) -> None:
        def disconnect() -> None:
            if self._connection is not None:
                self._connection.close()
                self._connection = None

        try:
            await self._in_thread(disconnect)
        finally:
            # The thread is idle now, so this does not hold up the event loop.
            self._executor.shutdown()

    async def _in_thread[T](self, work: Callable[[], T]) -> T:
        async def submit() -> T:
            loop = asyncio.get_running_loop()
            return await loop.run_in_executor(self._executor, work)

        try:
            return await finish_first(asyncio.create_task(submit()))
        except (sqlite3.Error, OSError) as error:
            raise StoreError(f"The Splice database cannot be used: {error}") from error


@asynccontextmanager
async def open_database(path: Path) -> AsyncIterator[Database]:
    database = Database()
    try:
        await database.open(path)
        yield database
    finally:
        await database.close()
