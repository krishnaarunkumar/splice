"""The database layout, as numbered steps that are never edited once released."""

import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager

from downloader.engine.models import DownloadError, ErrorCode


class StoreError(DownloadError):
    """The database cannot be used. The text never holds stored values."""

    code = ErrorCode.DATABASE


# Paths are BLOBs, because a Linux file name does not have to be valid text.
_FIRST = (
    """
    CREATE TABLE downloads (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        created_at TEXT NOT NULL,
        state TEXT NOT NULL,
        error TEXT,
        url TEXT NOT NULL,
        folder BLOB NOT NULL,
        networks TEXT,
        connections INTEGER NOT NULL,
        checksum_algorithm TEXT,
        checksum_digest TEXT,
        size INTEGER,
        etag TEXT,
        last_modified TEXT,
        piece_size INTEGER,
        wanted_name BLOB,
        part_path BLOB,
        part_inode INTEGER,
        final_path BLOB
    ) STRICT
    """,
    """
    CREATE TABLE pieces (
        download_id INTEGER NOT NULL REFERENCES downloads (id) ON DELETE CASCADE,
        piece_index INTEGER NOT NULL,
        PRIMARY KEY (download_id, piece_index)
    ) STRICT, WITHOUT ROWID
    """,
    """
    CREATE TABLE usage (
        download_id INTEGER NOT NULL REFERENCES downloads (id) ON DELETE CASCADE,
        network TEXT NOT NULL,
        day TEXT NOT NULL,
        type TEXT NOT NULL,
        bytes_used INTEGER NOT NULL,
        saved_bytes INTEGER NOT NULL,
        check_bytes INTEGER NOT NULL,
        pieces INTEGER NOT NULL,
        seconds REAL NOT NULL,
        PRIMARY KEY (download_id, network, day)
    ) STRICT, WITHOUT ROWID
    """,
    "CREATE INDEX usage_by_day ON usage (day, network)",
    "CREATE TABLE settings (name TEXT PRIMARY KEY, value TEXT NOT NULL) STRICT",
)

# The usage of removed downloads. Data limits still need it, but nothing else about
# those downloads is kept.
_SECOND = (
    """
    CREATE TABLE removed_usage (
        network TEXT NOT NULL,
        day TEXT NOT NULL,
        type TEXT NOT NULL,
        bytes_used INTEGER NOT NULL,
        PRIMARY KEY (network, day)
    ) STRICT, WITHOUT ROWID
    """,
)

# Usage was counted by interface name, but every Wi-Fi is wlan0. Now each recognised
# network has a number. What was counted before keeps its interface name.
_OLD_USAGE = """
    SELECT network, day, type FROM usage
    UNION ALL SELECT network, day, type FROM removed_usage
"""
_THIRD = (
    """
    CREATE TABLE networks (
        id INTEGER PRIMARY KEY,
        key TEXT NOT NULL UNIQUE,
        label TEXT NOT NULL,
        recognised INTEGER NOT NULL,
        name TEXT NOT NULL,
        type TEXT NOT NULL,
        daily_limit INTEGER
    ) STRICT
    """,
    # With MAX(), SQLite takes the type from the row with the newest day.
    f"""
    INSERT INTO networks (key, label, recognised, name, type)
    SELECT 'name:' || network, network, 0, network, type FROM (
        SELECT network, type, MAX(day) FROM ({_OLD_USAGE}) GROUP BY network
    ) ORDER BY network
    """,
    """
    CREATE TABLE new_usage (
        download_id INTEGER NOT NULL REFERENCES downloads (id) ON DELETE CASCADE,
        network_id INTEGER NOT NULL REFERENCES networks (id),
        day TEXT NOT NULL,
        bytes_used INTEGER NOT NULL,
        saved_bytes INTEGER NOT NULL,
        check_bytes INTEGER NOT NULL,
        pieces INTEGER NOT NULL,
        seconds REAL NOT NULL,
        PRIMARY KEY (download_id, network_id, day)
    ) STRICT, WITHOUT ROWID
    """,
    """
    INSERT INTO new_usage
    SELECT download_id, networks.id, day, bytes_used, saved_bytes, check_bytes,
           pieces, seconds
    FROM usage JOIN networks ON key = 'name:' || network
    """,
    "DROP TABLE usage",
    "ALTER TABLE new_usage RENAME TO usage",
    "CREATE INDEX usage_by_day ON usage (day, network_id)",
    """
    CREATE TABLE new_removed_usage (
        network_id INTEGER NOT NULL REFERENCES networks (id),
        day TEXT NOT NULL,
        bytes_used INTEGER NOT NULL,
        PRIMARY KEY (network_id, day)
    ) STRICT, WITHOUT ROWID
    """,
    """
    INSERT INTO new_removed_usage
    SELECT networks.id, day, bytes_used
    FROM removed_usage JOIN networks ON key = 'name:' || network
    """,
    "DROP TABLE removed_usage",
    "ALTER TABLE new_removed_usage RENAME TO removed_usage",
    # NULL for the pieces that were saved before this change.
    "ALTER TABLE pieces ADD COLUMN network_id INTEGER REFERENCES networks (id)",
    "ALTER TABLE downloads ADD COLUMN error_code TEXT",
)

# How a download ended. All are NULL for downloads that ended before this change.
_FOURTH = (
    "ALTER TABLE downloads ADD COLUMN sha256 TEXT",
    "ALTER TABLE downloads ADD COLUMN checksum_result TEXT",
    "ALTER TABLE downloads ADD COLUMN completed_at TEXT",
)

# The number and the colour of each network in a download. `look` of a network is the
# one that it had last, so that a later download can use it again. Networks without an
# identity get no seat here, because nobody knows which network wlan0 was.
_FIFTH = (
    "ALTER TABLE networks ADD COLUMN look INTEGER",
    """
    CREATE TABLE seats (
        download_id INTEGER NOT NULL REFERENCES downloads (id) ON DELETE CASCADE,
        network_id INTEGER NOT NULL REFERENCES networks (id),
        number INTEGER NOT NULL,
        look INTEGER NOT NULL,
        PRIMARY KEY (download_id, network_id),
        UNIQUE (download_id, number),
        UNIQUE (download_id, look)
    ) STRICT, WITHOUT ROWID
    """,
    # The 6 is the number of colours at the time of this step.
    """
    UPDATE networks SET look = (
        SELECT COUNT(*) FROM networks AS older
        WHERE older.recognised AND older.id < networks.id
    ) % 6 WHERE recognised
    """,
    # With more than six networks two could have the same look, so then all of this
    # download are counted through. Otherwise each one gets its own.
    """
    INSERT INTO seats
    SELECT download_id, network_id, number,
           CASE WHEN MAX(same) OVER (PARTITION BY download_id) > 1
                THEN number - 1 ELSE look END
    FROM (
        SELECT download_id, network_id, look,
               ROW_NUMBER() OVER (PARTITION BY download_id ORDER BY network_id)
                   AS number,
               COUNT(*) OVER (PARTITION BY download_id, look) AS same
        FROM (SELECT DISTINCT download_id, network_id FROM usage)
        JOIN networks ON networks.id = network_id WHERE recognised
    )
    """,
)

# Migration 1 is the first item. Add new ones at the end.
MIGRATIONS: Sequence[Sequence[str]] = (_FIRST, _SECOND, _THIRD, _FOURTH, _FIFTH)


@contextmanager
def transaction(connection: sqlite3.Connection) -> Iterator[None]:
    """Everything inside is saved together or not at all."""
    # IMMEDIATE takes the write lock now, so what we read first stays true.
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield
        connection.execute("COMMIT")
    except BaseException:
        # Some errors, such as a full disk, already ended the transaction.
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise


def migrate(
    connection: sqlite3.Connection, migrations: Sequence[Sequence[str]] = MIGRATIONS
) -> None:
    """Bring the database to the newest layout, in one transaction."""
    with transaction(connection):
        version: int = connection.execute("PRAGMA user_version").fetchone()[0]
        if version > len(migrations):
            raise StoreError(
                "The database was made by a newer version of Splice. "
                "Update Splice to use it."
            )
        for statements in migrations[version:]:
            for statement in statements:
                connection.execute(statement)
        # PRAGMA takes no parameters. This is our own number, not user input.
        connection.execute(f"PRAGMA user_version = {len(migrations)}")
