import asyncio
import os
import signal
import sqlite3
import stat
import sys
import threading
import time
from collections.abc import AsyncIterator
from contextlib import closing
from datetime import date
from pathlib import Path

import pytest

from downloader.engine.models import Checksum, DownloadRequest, FileVersion
from downloader.engine.states import DownloadState, InvalidStateChangeError
from downloader.netif.models import NetworkType
from downloader.store.database import Database, default_state_folder, open_database
from downloader.store.downloads import DownloadStore
from downloader.store.locks import pause_interrupted
from downloader.store.locks_linux import FileLocks
from downloader.store.migrations import MIGRATIONS, StoreError, migrate
from downloader.store.models import PartRecord, Usage
from downloader.store.settings import SettingsStore

URL = "https://example.com/file.iso?token=secret"
MONDAY, TUESDAY = date(2026, 12, 28), date(2026, 12, 29)


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "state" / "splice.db"


@pytest.fixture
async def database(path: Path) -> AsyncIterator[Database]:
    async with open_database(path) as database:
        yield database


@pytest.fixture
def store(database: Database) -> DownloadStore:
    return DownloadStore(database)


def a_part(folder: Path, name: str = "file.iso") -> PartRecord:
    version = FileVersion(1000, '"v1"', "yesterday")
    return PartRecord(folder / f"{name}.part", 42, name, version, 100)


def wifi(day: date, used: int, saved: int = 0, pieces: int = 0) -> Usage:
    return Usage("wlan0", NetworkType.WIFI, day, used, saved, 1, pieces, 0.5)


async def test_records_survive_closing(path: Path, tmp_path: Path) -> None:
    # Linux allows names that are not valid UTF-8.
    folder = tmp_path / os.fsdecode(b"caf\xe9")
    checksum = Checksum("sha256", "0" * 64)
    request = DownloadRequest(URL, folder, ("wlan0", "usb0"), 3, checksum)
    part = a_part(folder, os.fsdecode(b"\xff.iso"))
    async with open_database(path) as database:
        store = DownloadStore(database)
        added = await store.add(request)
        assert (added.state, added.part) == (DownloadState.QUEUED, None)
        await store.set_part(added.id, part)
        await store.save_progress(added.id, [0, 3], [wifi(MONDAY, 200, 200, 2)])
        await SettingsStore(database).set("folder", "/a")
        await SettingsStore(database).set("folder", "/b")
    async with open_database(path) as database:
        store = DownloadStore(database)
        record = await store.get(added.id)
        assert await store.list_all() == [record]
        assert (record.request, record.part) == (request, part)
        assert await store.completed_pieces(added.id) == {0, 3}
        assert await store.usage(added.id) == [wifi(MONDAY, 200, 200, 2)]
        assert await SettingsStore(database).get("folder") == "/b"
        assert await SettingsStore(database).get("unknown") is None


async def test_folder_is_stored_as_a_full_path(
    store: DownloadStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    record = await store.add(DownloadRequest(URL, Path("sub")))
    assert record.request.folder == tmp_path / "sub"
    assert record.request.networks is None


async def test_other_users_cannot_read_the_links(
    store: DownloadStore, path: Path, tmp_path: Path
) -> None:
    await store.add(DownloadRequest(URL, tmp_path))
    files = list(path.parent.iterdir())
    assert path in files
    assert len(files) > 1  # the WAL file holds links too
    for item in (path.parent, *files):
        assert stat.S_IMODE(item.stat().st_mode) & 0o077 == 0


async def test_state_changes_are_checked(store: DownloadStore, tmp_path: Path) -> None:
    number = (await store.add(DownloadRequest(URL, tmp_path))).id
    with pytest.raises(InvalidStateChangeError):
        await store.change_state(number, DownloadState.COMPLETED)
    assert (await store.get(number)).state is DownloadState.QUEUED
    await store.change_state(number, DownloadState.FAILED, "The disk is full.")
    assert (await store.get(number)).error == "The disk is full."
    await store.change_state(number, DownloadState.QUEUED)
    assert (await store.get(number)).error is None
    with pytest.raises(StoreError, match="no download with the ID 99"):
        await store.change_state(99, DownloadState.CHECKING)


async def test_usage_is_added_up_for_each_day(
    store: DownloadStore, tmp_path: Path
) -> None:
    number = (await store.add(DownloadRequest(URL, tmp_path))).id
    usb = Usage("usb0", NetworkType.USB_TETHER, MONDAY, bytes_used=7)
    await store.save_progress(number, [], [wifi(MONDAY, 10), usb])
    await store.save_progress(number, [1], [wifi(MONDAY, 5, 4, 1)])
    # The same download after midnight.
    await store.save_progress(number, [], [wifi(TUESDAY, 3)])
    assert await store.usage(number) == [
        usb,
        Usage("wlan0", NetworkType.WIFI, MONDAY, 15, 4, 2, 1, 1.0),
        wifi(TUESDAY, 3),
    ]


async def test_pieces_and_usage_are_saved_together(
    store: DownloadStore, tmp_path: Path
) -> None:
    number = (await store.add(DownloadRequest(URL, tmp_path))).id
    await store.save_progress(number, [1], [wifi(MONDAY, 10)])
    with pytest.raises(StoreError):
        await store.save_progress(number, [2, 1], [wifi(MONDAY, 10)])
    # Nothing of the failed call was kept, so repeating it counts nothing twice.
    assert await store.completed_pieces(number) == {1}
    assert (await store.usage(number))[0].bytes_used == 10


async def test_new_part_forgets_pieces_but_not_used_data(
    store: DownloadStore, tmp_path: Path
) -> None:
    number = (await store.add(DownloadRequest(URL, tmp_path))).id
    await store.set_part(number, a_part(tmp_path))
    await store.save_progress(number, [0], [wifi(MONDAY, 100, 100, 1)])
    await store.set_part(number, a_part(tmp_path, "other"))
    assert await store.completed_pieces(number) == set()
    assert await store.usage(number) == [wifi(MONDAY, 100)]


async def test_removing_keeps_what_each_network_used_each_day(
    store: DownloadStore, tmp_path: Path
) -> None:
    usb = Usage("usb0", NetworkType.USB_TETHER, TUESDAY, bytes_used=7)
    numbers = []
    for _ in range(3):
        number = (await store.add(DownloadRequest(URL, tmp_path))).id
        await store.save_progress(
            number, [0], [wifi(MONDAY, 5), wifi(TUESDAY, 10), usb]
        )
        numbers.append(number)
    monday, tuesday = {"wlan0": 15}, {"wlan0": 30, "usb0": 21}
    # The rows of two removed downloads have to be added up, not replaced.
    for removed in [None, *numbers]:
        if removed is not None:
            await store.remove(removed)
        assert await store.used_on(MONDAY) == monday
        assert await store.used_on(TUESDAY) == tuesday
    assert await store.list_all() == []
    assert await store.completed_pieces(numbers[0]) == set()


async def test_ids_are_never_used_again(path: Path, tmp_path: Path) -> None:
    for expected in (1, 2, 3):
        # Also not after closing, when the newest download is the removed one.
        async with open_database(path) as database:
            store = DownloadStore(database)
            assert (await store.add(DownloadRequest(URL, tmp_path))).id == expected
            await store.remove(expected)


def stored_bytes(path: Path) -> bytes:
    """Everything in the database file and the files that SQLite puts next to it."""
    return b"".join(item.read_bytes() for item in path.parent.iterdir())


async def test_removed_link_cannot_be_found_in_the_files(
    path: Path, tmp_path: Path
) -> None:
    async with open_database(path) as database:
        store = DownloadStore(database)
        number = (await store.add(DownloadRequest(URL, tmp_path))).id
        await store.add(DownloadRequest("https://example.com/other", tmp_path))
    assert b"token=secret" in stored_bytes(path)
    async with open_database(path) as database:
        await DownloadStore(database).remove(number)
    assert b"secret" not in stored_bytes(path)


async def test_all_work_uses_one_other_thread(database: Database) -> None:
    async with asyncio.TaskGroup() as group:
        tasks = [
            group.create_task(database.run(lambda _: threading.get_ident()))
            for _ in range(20)
        ]
    threads = {task.result() for task in tasks}
    assert len(threads) == 1
    assert threads != {threading.get_ident()}


async def test_cancelled_work_still_finishes(
    store: DownloadStore, database: Database, tmp_path: Path
) -> None:
    started = threading.Event()

    def slow(_: sqlite3.Connection) -> None:
        started.set()
        time.sleep(0.1)

    blocking = asyncio.create_task(database.run(slow))
    await asyncio.to_thread(started.wait)
    adding = asyncio.create_task(store.add(DownloadRequest(URL, tmp_path)))
    await asyncio.sleep(0)
    adding.cancel()
    with pytest.raises(asyncio.CancelledError):
        await adding
    await blocking
    assert len(await store.list_all()) == 1


async def test_closed_database(path: Path) -> None:
    async with open_database(path) as database:
        pass
    with pytest.raises(RuntimeError, match="after shutdown"):
        await database.run(lambda _: None)


async def test_unusable_database(tmp_path: Path) -> None:
    broken = tmp_path / "broken.db"
    broken.write_text("this is not a database, but it is long enough" * 100)
    with pytest.raises(StoreError, match="cannot be used"):
        async with open_database(broken):
            pass
    assert broken.read_text().startswith("this is not")


def version_of(connection: sqlite3.Connection) -> int:
    version: int = connection.execute("PRAGMA user_version").fetchone()[0]
    return version


def test_migrations_run_once_and_in_order() -> None:
    steps = [("CREATE TABLE a (x)",), ("ALTER TABLE a ADD COLUMN y",)]
    with closing(sqlite3.connect(":memory:", autocommit=True)) as connection:
        migrate(connection, steps[:1])
        connection.execute("INSERT INTO a VALUES (1)")
        migrate(connection, steps)
        migrate(connection, steps)
        assert version_of(connection) == 2
        assert connection.execute("SELECT * FROM a").fetchall() == [(1, None)]


def test_old_database_is_migrated_with_its_data() -> None:
    with closing(sqlite3.connect(":memory:", autocommit=True)) as connection:
        migrate(connection, MIGRATIONS[:1])
        connection.execute(
            "INSERT INTO downloads (created_at, state, url, folder, connections)"
            " VALUES ('now', 'paused', 'https://a/b', x'2f', 2)"
        )
        migrate(connection)
        assert version_of(connection) == len(MIGRATIONS)
        assert connection.execute("SELECT id, state FROM downloads").fetchall() == [
            (1, "paused")
        ]
        assert connection.execute("SELECT * FROM removed_usage").fetchall() == []


def test_failed_migration_changes_nothing() -> None:
    steps = [("CREATE TABLE a (x)", "this is not SQL")]
    with closing(sqlite3.connect(":memory:", autocommit=True)) as connection:
        with pytest.raises(sqlite3.OperationalError):
            migrate(connection, steps)
        assert version_of(connection) == 0
        assert connection.execute("SELECT * FROM sqlite_schema").fetchall() == []


def test_database_of_a_newer_version_is_refused() -> None:
    with closing(sqlite3.connect(":memory:", autocommit=True)) as connection:
        connection.execute(f"PRAGMA user_version = {len(MIGRATIONS) + 1}")
        with pytest.raises(StoreError, match="newer version"):
            migrate(connection)


async def test_several_processes_can_open_a_new_database(path: Path) -> None:
    code = (
        "import asyncio, sys\n"
        "from pathlib import Path\n"
        "from downloader.engine.models import DownloadRequest\n"
        "from downloader.store.database import open_database\n"
        "from downloader.store.downloads import DownloadStore\n"
        "async def main():\n"
        "    async with open_database(Path(sys.argv[1])) as database:\n"
        "        for _ in range(5):\n"
        "            await DownloadStore(database).add(\n"
        "                DownloadRequest('https://example.com', Path()))\n"
        "asyncio.run(main())\n"
    )
    processes = [
        await asyncio.create_subprocess_exec(sys.executable, "-c", code, str(path))
        for _ in range(4)
    ]
    assert [await process.wait() for process in processes] == [0] * 4
    async with open_database(path) as database:
        assert len(await DownloadStore(database).list_all()) == 20


async def test_killed_download_becomes_paused(
    store: DownloadStore, tmp_path: Path
) -> None:
    """Another process holds the lock until SIGKILL; only then is it paused."""
    locks = FileLocks(tmp_path / "locks")
    running = (await store.add(DownloadRequest(URL, tmp_path))).id
    queued = (await store.add(DownloadRequest(URL, tmp_path))).id
    await store.change_state(running, DownloadState.CHECKING)
    code = (
        "import sys, time\n"
        "from pathlib import Path\n"
        "from downloader.store.locks_linux import FileLocks\n"
        "lock = FileLocks(Path(sys.argv[1])).try_lock(int(sys.argv[2]))\n"
        "print('locked' if lock else 'busy', flush=True)\n"
        "time.sleep(60)\n"
    )
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-c", code, str(tmp_path / "locks"), str(running),
        stdout=asyncio.subprocess.PIPE,
    )  # fmt: skip
    try:
        assert process.stdout is not None
        assert await process.stdout.readline() == b"locked\n"
        assert locks.try_lock(running) is None
        assert await pause_interrupted(store, locks) == []
        assert (await store.get(running)).state is DownloadState.CHECKING
    finally:
        process.send_signal(signal.SIGKILL)
        await process.communicate()
    assert await pause_interrupted(store, locks) == [running]
    assert (await store.get(running)).state is DownloadState.PAUSED
    assert (await store.get(queued)).state is DownloadState.QUEUED
    lock = locks.try_lock(running)
    assert lock is not None  # pause_interrupted gave it back
    lock.release()


def test_state_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    assert default_state_folder() == tmp_path / "splice"
    monkeypatch.setenv("HOME", "/home/someone")
    for useless in ("", "relative"):
        monkeypatch.setenv("XDG_STATE_HOME", useless)
        assert default_state_folder() == Path("/home/someone/.local/state/splice")
