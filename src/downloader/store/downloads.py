"""Read and write download records. Every method is one transaction."""

import json
import os
import sqlite3
from collections.abc import Collection, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import urlsplit

from downloader.engine.models import Checksum, DownloadRequest, FileVersion
from downloader.engine.states import DownloadState, check_change
from downloader.netif.models import NetworkType
from downloader.store.database import Database
from downloader.store.migrations import StoreError, transaction
from downloader.store.models import DownloadRecord, PartRecord, Usage

_ADD_USAGE = """
    INSERT INTO usage (download_id, network, day, type, bytes_used, saved_bytes,
                       check_bytes, pieces, seconds)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT DO UPDATE SET
        type = excluded.type,
        bytes_used = bytes_used + excluded.bytes_used,
        saved_bytes = saved_bytes + excluded.saved_bytes,
        check_bytes = check_bytes + excluded.check_bytes,
        pieces = pieces + excluded.pieces,
        seconds = seconds + excluded.seconds
"""


def _path(value: bytes) -> Path:
    return Path(os.fsdecode(value))


def _networks_text(networks: tuple[str, ...] | None) -> str | None:
    """None means every network."""
    return None if networks is None else json.dumps(networks)


def _request(row: sqlite3.Row) -> DownloadRequest:
    networks = row["networks"]
    algorithm = row["checksum_algorithm"]
    return DownloadRequest(
        row["url"],
        _path(row["folder"]),
        None if networks is None else tuple(json.loads(networks)),
        row["connections"],
        None if algorithm is None else Checksum(algorithm, row["checksum_digest"]),
    )


def _part(row: sqlite3.Row) -> PartRecord | None:
    if row["part_path"] is None:
        return None
    return PartRecord(
        _path(row["part_path"]),
        row["part_inode"],
        os.fsdecode(row["wanted_name"]),
        FileVersion(row["size"], row["etag"], row["last_modified"]),
        row["piece_size"],
    )


def _record(row: sqlite3.Row) -> DownloadRecord:
    return DownloadRecord(
        row["id"],
        row["created_at"],
        DownloadState(row["state"]),
        row["error"],
        _request(row),
        _part(row),
        None if row["final_path"] is None else _path(row["final_path"]),
    )


def _without_query(url: str) -> str:
    """Tokens are usually in the query. A finished download needs them no more."""
    return urlsplit(url)._replace(query="", fragment="").geturl()


def _find(connection: sqlite3.Connection, download_id: int) -> DownloadRecord:
    row = connection.execute(
        "SELECT * FROM downloads WHERE id = ?", (download_id,)
    ).fetchone()
    if row is None:
        raise StoreError(f"There is no download with the ID {download_id}.")
    return _record(row)


def _forget_pieces(connection: sqlite3.Connection, download_id: int) -> None:
    connection.execute("DELETE FROM pieces WHERE download_id = ?", (download_id,))
    # The data was used, so bytes_used stays. It is just not in the file.
    connection.execute(
        "UPDATE usage SET saved_bytes = 0, pieces = 0 WHERE download_id = ?",
        (download_id,),
    )


class DownloadStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    async def add(self, request: DownloadRequest) -> DownloadRecord:
        checksum = request.checksum
        options = (
            _networks_text(request.networks),
            request.connections,
            checksum.algorithm if checksum else None,
            checksum.digest if checksum else None,
        )

        def work(connection: sqlite3.Connection) -> DownloadRecord:
            values = (
                datetime.now(UTC).isoformat(timespec="seconds"),
                DownloadState.QUEUED.value,
                request.url,
                # Resume may be started from another folder.
                os.fsencode(os.path.abspath(request.folder)),
                *options,
            )
            with transaction(connection):
                added = connection.execute(
                    "INSERT INTO downloads (created_at, state, url, folder, networks,"
                    " connections, checksum_algorithm, checksum_digest)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    values,
                ).lastrowid
                assert added is not None
                return _find(connection, added)

        return await self._database.run(work)

    async def get(self, download_id: int) -> DownloadRecord:
        return await self._database.run(lambda c: _find(c, download_id))

    async def list_all(self) -> list[DownloadRecord]:
        def work(connection: sqlite3.Connection) -> list[DownloadRecord]:
            rows = connection.execute("SELECT * FROM downloads ORDER BY id")
            return [_record(row) for row in rows]

        return await self._database.run(work)

    async def change_state(
        self, download_id: int, new: DownloadState, error: str | None = None
    ) -> None:
        """Refuse a change that makes no sense, whatever the caller believed."""

        def work(connection: sqlite3.Connection) -> None:
            with transaction(connection):
                check_change(_find(connection, download_id).state, new)
                connection.execute(
                    "UPDATE downloads SET state = ?, error = ? WHERE id = ?",
                    (new.value, error, download_id),
                )

        await self._database.run(work)

    async def set_part(self, download_id: int, part: PartRecord) -> None:
        """Remember a new, empty file. Pieces of an older one no longer count."""
        version = part.version
        values = (
            version.size,
            version.etag,
            version.last_modified,
            part.piece_size,
            os.fsencode(part.wanted_name),
            os.fsencode(part.path),
            part.inode,
            download_id,
        )

        def work(connection: sqlite3.Connection) -> None:
            with transaction(connection):
                _find(connection, download_id)
                connection.execute(
                    "UPDATE downloads SET size = ?, etag = ?, last_modified = ?,"
                    " piece_size = ?, wanted_name = ?, part_path = ?, part_inode = ?,"
                    " final_path = NULL WHERE id = ?",
                    values,
                )
                _forget_pieces(connection, download_id)

        await self._database.run(work)

    async def set_part_inode(self, download_id: int, inode: int) -> None:
        """The user confirmed that the file is still the same one."""

        def work(connection: sqlite3.Connection) -> None:
            with transaction(connection):
                connection.execute(
                    "UPDATE downloads SET part_inode = ? WHERE id = ?",
                    (inode, download_id),
                )

        await self._database.run(work)

    async def replace_link(
        self, download_id: int, url: str, version: FileVersion
    ) -> None:
        def work(connection: sqlite3.Connection) -> None:
            with transaction(connection):
                connection.execute(
                    "UPDATE downloads SET url = ?, size = ?, etag = ?,"
                    " last_modified = ? WHERE id = ?",
                    (
                        url,
                        version.size,
                        version.etag,
                        version.last_modified,
                        download_id,
                    ),
                )

        await self._database.run(work)

    async def set_networks(
        self, download_id: int, networks: tuple[str, ...] | None
    ) -> None:
        def work(connection: sqlite3.Connection) -> None:
            with transaction(connection):
                connection.execute(
                    "UPDATE downloads SET networks = ? WHERE id = ?",
                    (_networks_text(networks), download_id),
                )

        await self._database.run(work)

    async def cancel(self, download_id: int) -> None:
        """Forget the file and its pieces. The used data stays counted."""

        def work(connection: sqlite3.Connection) -> None:
            with transaction(connection):
                state = _find(connection, download_id).state
                check_change(state, DownloadState.CANCELLED)
                connection.execute(
                    "UPDATE downloads SET state = ?, error = NULL, size = NULL,"
                    " etag = NULL, last_modified = NULL, piece_size = NULL,"
                    " wanted_name = NULL, part_path = NULL, part_inode = NULL,"
                    " final_path = NULL WHERE id = ?",
                    (DownloadState.CANCELLED.value, download_id),
                )
                _forget_pieces(connection, download_id)

        await self._database.run(work)

    async def remove(self, download_id: int) -> None:
        """Forget a download, but not the data that it used.

        Its ID is never given to another one, because of AUTOINCREMENT.
        """

        def work(connection: sqlite3.Connection) -> None:
            with transaction(connection):
                _find(connection, download_id)
                connection.execute(
                    "INSERT INTO removed_usage (network, day, type, bytes_used)"
                    " SELECT network, day, type, bytes_used FROM usage"
                    " WHERE download_id = ?"
                    " ON CONFLICT DO UPDATE SET type = excluded.type,"
                    " bytes_used = bytes_used + excluded.bytes_used",
                    (download_id,),
                )
                # This also deletes its rows in `pieces` and `usage`.
                connection.execute("DELETE FROM downloads WHERE id = ?", (download_id,))

        await self._database.run(work)

    async def used_on(self, day: date) -> dict[str, int]:
        """All bytes of each network on one day, also of removed downloads."""

        def work(connection: sqlite3.Connection) -> dict[str, int]:
            rows = connection.execute(
                "SELECT network, SUM(bytes_used) AS used FROM ("
                " SELECT network, day, bytes_used FROM usage"
                " UNION ALL SELECT network, day, bytes_used FROM removed_usage"
                ") WHERE day = ? GROUP BY network",
                (day.isoformat(),),
            )
            return {row["network"]: row["used"] for row in rows}

        return await self._database.run(work)

    async def set_final_path(self, download_id: int, path: Path | None) -> None:
        def work(connection: sqlite3.Connection) -> None:
            with transaction(connection):
                connection.execute(
                    "UPDATE downloads SET final_path = ? WHERE id = ?",
                    (None if path is None else os.fsencode(path), download_id),
                )

        await self._database.run(work)

    async def complete(self, download_id: int) -> None:
        """The last change of state. It also forgets the secret part of the link."""

        def work(connection: sqlite3.Connection) -> None:
            with transaction(connection):
                record = _find(connection, download_id)
                check_change(record.state, DownloadState.COMPLETED)
                connection.execute(
                    "UPDATE downloads SET state = ?, error = NULL, url = ?"
                    " WHERE id = ?",
                    (
                        DownloadState.COMPLETED.value,
                        _without_query(record.request.url),
                        download_id,
                    ),
                )

        await self._database.run(work)

    async def save_progress(
        self, download_id: int, pieces: Collection[int], usage: Sequence[Usage]
    ) -> None:
        """Add pieces that are safely on disk, and usage since the last save.

        Both go in one transaction, so a kill cannot separate them. A piece that is
        recorded twice is an error, not something to ignore.
        """
        piece_rows = [(download_id, index) for index in pieces]
        usage_rows = [
            (
                download_id,
                item.network,
                item.day.isoformat(),
                item.type.value,
                item.bytes_used,
                item.saved_bytes,
                item.check_bytes,
                item.pieces,
                item.seconds,
            )
            for item in usage
        ]

        def work(connection: sqlite3.Connection) -> None:
            with transaction(connection):
                connection.executemany("INSERT INTO pieces VALUES (?, ?)", piece_rows)
                connection.executemany(_ADD_USAGE, usage_rows)

        await self._database.run(work)

    async def completed_pieces(self, download_id: int) -> set[int]:
        def work(connection: sqlite3.Connection) -> set[int]:
            rows = connection.execute(
                "SELECT piece_index FROM pieces WHERE download_id = ?", (download_id,)
            )
            return {row["piece_index"] for row in rows}

        return await self._database.run(work)

    async def saved_bytes(self) -> dict[int, int]:
        """How much of each download is safely in its file."""

        def work(connection: sqlite3.Connection) -> dict[int, int]:
            rows = connection.execute(
                "SELECT download_id, SUM(saved_bytes) AS saved FROM usage"
                " GROUP BY download_id"
            )
            return {row["download_id"]: row["saved"] for row in rows}

        return await self._database.run(work)

    async def usage(self, download_id: int) -> list[Usage]:
        def work(connection: sqlite3.Connection) -> list[Usage]:
            rows = connection.execute(
                "SELECT * FROM usage WHERE download_id = ? ORDER BY day, network",
                (download_id,),
            )
            return [
                Usage(
                    row["network"],
                    NetworkType(row["type"]),
                    date.fromisoformat(row["day"]),
                    row["bytes_used"],
                    row["saved_bytes"],
                    row["check_bytes"],
                    row["pieces"],
                    row["seconds"],
                )
                for row in rows
            ]

        return await self._database.run(work)
