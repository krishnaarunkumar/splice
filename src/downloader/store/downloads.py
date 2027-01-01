"""Read and write download records. Every method is one transaction."""

import json
import os
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import urlsplit

from downloader.engine.models import Checksum, DownloadRequest, ErrorCode, FileVersion
from downloader.engine.states import FINISHED_STATES, DownloadState, check_change
from downloader.store.database import Database
from downloader.store.logins import LoginStore
from downloader.store.migrations import StoreError, transaction
from downloader.store.models import (
    UNKNOWN_NETWORK,
    ChecksumResult,
    DownloadRecord,
    PartRecord,
    Usage,
)
from downloader.store.networks import NetworkStore
from downloader.store.settings import SettingsStore

_ADD_USAGE = """
    INSERT INTO usage (download_id, network_id, day, bytes_used, saved_bytes,
                       check_bytes, pieces, seconds)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT DO UPDATE SET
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
        None if row["error_code"] is None else ErrorCode(row["error_code"]),
        row["sha256"],
        None if (result := row["checksum_result"]) is None else ChecksumResult(result),
        row["completed_at"],
    )


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _without_query(url: str) -> str:
    """Tokens are usually in the query. A finished download needs them no more."""
    return urlsplit(url)._replace(query="", fragment="").geturl()


def _find(connection: sqlite3.Connection, download_id: int) -> DownloadRecord:
    row = connection.execute(
        "SELECT * FROM downloads WHERE id = ?", (download_id,)
    ).fetchone()
    if row is None:
        raise StoreError(
            f"There is no download with the ID {download_id}.", ErrorCode.NOT_FOUND
        )
    return _record(row)


def _forget_pieces(connection: sqlite3.Connection, download_id: int) -> None:
    connection.execute("DELETE FROM pieces WHERE download_id = ?", (download_id,))
    # The data was used, so bytes_used stays. It is just not in the file.
    connection.execute(
        "UPDATE usage SET saved_bytes = 0, pieces = 0 WHERE download_id = ?",
        (download_id,),
    )


# Only our own words, so they can be part of the SQL text.
_FINISHED = ", ".join(f"'{state.value}'" for state in sorted(FINISHED_STATES))


class DownloadStore:
    def __init__(self, database: Database) -> None:
        self._database = database
        self.networks = NetworkStore(database)
        self.settings = SettingsStore(database)
        self.logins = LoginStore(database)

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
                _now(),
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

    async def list_active(self) -> list[DownloadRecord]:
        """Every download that still has something to do, oldest first."""

        def work(connection: sqlite3.Connection) -> list[DownloadRecord]:
            rows = connection.execute(
                f"SELECT * FROM downloads WHERE state NOT IN ({_FINISHED}) ORDER BY id"
            )
            return [_record(row) for row in rows]

        return await self._database.run(work)

    async def list_finished(
        self, *, before: int | None, limit: int
    ) -> list[DownloadRecord]:
        """Completed and cancelled ones, newest first, with an ID below `before`."""

        def work(connection: sqlite3.Connection) -> list[DownloadRecord]:
            rows = connection.execute(
                f"SELECT * FROM downloads WHERE state IN ({_FINISHED})"
                " AND (?1 IS NULL OR id < ?1) ORDER BY id DESC LIMIT ?2",
                (before, limit),
            )
            return [_record(row) for row in rows]

        return await self._database.run(work)

    async def change_state(
        self,
        download_id: int,
        new: DownloadState,
        error: str | None = None,
        code: ErrorCode | None = None,
    ) -> None:
        """Refuse a change that makes no sense, whatever the caller believed."""
        # Every other change, such as a retry, clears it: the old result is over.
        is_wrong = code is ErrorCode.WRONG_CHECKSUM
        result = ChecksumResult.WRONG.value if is_wrong else None

        def work(connection: sqlite3.Connection) -> None:
            with transaction(connection):
                check_change(_find(connection, download_id).state, new)
                connection.execute(
                    "UPDATE downloads SET state = ?, error = ?, error_code = ?,"
                    " checksum_result = ? WHERE id = ?",
                    (
                        new.value,
                        error,
                        code.value if code else None,
                        result,
                        download_id,
                    ),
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
                    " final_path = NULL, sha256 = NULL, checksum_result = NULL"
                    " WHERE id = ?",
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
                    "UPDATE downloads SET state = ?, error = NULL, error_code = NULL,"
                    " size = NULL,"
                    " etag = NULL, last_modified = NULL, piece_size = NULL,"
                    " wanted_name = NULL, part_path = NULL, part_inode = NULL,"
                    " final_path = NULL, sha256 = NULL, checksum_result = NULL"
                    " WHERE id = ?",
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
                    "INSERT INTO removed_usage (network_id, day, bytes_used)"
                    " SELECT network_id, day, bytes_used FROM usage"
                    " WHERE download_id = ?"
                    " ON CONFLICT DO UPDATE SET"
                    " bytes_used = bytes_used + excluded.bytes_used",
                    (download_id,),
                )
                # This also deletes its rows in `pieces` and `usage`.
                connection.execute("DELETE FROM downloads WHERE id = ?", (download_id,))

        await self._database.run(work)

    async def used_on(self, day: date) -> dict[int, int]:
        """All bytes of each network on one day, also of removed downloads."""

        def work(connection: sqlite3.Connection) -> dict[int, int]:
            rows = connection.execute(
                "SELECT network_id, SUM(bytes_used) AS used FROM ("
                " SELECT network_id, day, bytes_used FROM usage"
                " UNION ALL SELECT network_id, day, bytes_used FROM removed_usage"
                ") WHERE day = ? GROUP BY network_id",
                (day.isoformat(),),
            )
            return {row["network_id"]: row["used"] for row in rows}

        return await self._database.run(work)

    async def record_as_one_piece(
        self, download_id: int, size: int, network: int
    ) -> None:
        """A file that came in one go is complete, so it counts as one saved piece."""

        def work(connection: sqlite3.Connection) -> None:
            with transaction(connection):
                connection.execute(
                    "UPDATE downloads SET size = ?, piece_size = ? WHERE id = ?",
                    (size, size, download_id),
                )
                connection.execute(
                    "INSERT INTO pieces (download_id, piece_index, network_id)"
                    " VALUES (?, 0, ?)",
                    (download_id, network),
                )

        await self._database.run(work)

    async def set_final_path(
        self, download_id: int, path: Path | None, sha256: str | None = None
    ) -> None:
        """Both together: after a kill, the file is complete and not read again."""

        def work(connection: sqlite3.Connection) -> None:
            with transaction(connection):
                connection.execute(
                    "UPDATE downloads SET final_path = ?, sha256 = ? WHERE id = ?",
                    (None if path is None else os.fsencode(path), sha256, download_id),
                )

        await self._database.run(work)

    async def complete(self, download_id: int) -> None:
        """The last change of state. It also forgets the secret part of the link.

        With a checksum, a file gets its final name only if it was right.
        """

        def work(connection: sqlite3.Connection) -> None:
            with transaction(connection):
                record = _find(connection, download_id)
                check_change(record.state, DownloadState.COMPLETED)
                given = record.request.checksum is not None
                result = ChecksumResult.MATCHES if given else ChecksumResult.NOT_GIVEN
                connection.execute(
                    "UPDATE downloads SET state = ?, error = NULL, error_code = NULL,"
                    " url = ?, checksum_result = ?, completed_at = ? WHERE id = ?",
                    (
                        DownloadState.COMPLETED.value,
                        _without_query(record.request.url),
                        result.value,
                        _now(),
                        download_id,
                    ),
                )

        await self._database.run(work)

    async def save_progress(
        self, download_id: int, pieces: Mapping[int, int], usage: Sequence[Usage]
    ) -> None:
        """Add pieces that are safely on disk, and usage since the last save.

        `pieces` says for each piece number which network fetched it.

        Both go in one transaction, so a kill cannot separate them. A piece that is
        recorded twice is an error, not something to ignore.
        """
        piece_rows = [(download_id, *item) for item in pieces.items()]
        usage_rows = [
            (
                download_id,
                item.network,
                item.day.isoformat(),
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
                connection.executemany(
                    "INSERT INTO pieces (download_id, piece_index, network_id)"
                    " VALUES (?, ?, ?)",
                    piece_rows,
                )
                connection.executemany(_ADD_USAGE, usage_rows)

        await self._database.run(work)

    async def completed_pieces(self, download_id: int) -> dict[int, int]:
        """Each recorded piece, and the number of the network that fetched it."""

        def work(connection: sqlite3.Connection) -> dict[int, int]:
            rows = connection.execute(
                "SELECT piece_index, network_id FROM pieces WHERE download_id = ?",
                (download_id,),
            )
            return {
                row["piece_index"]: row["network_id"] or UNKNOWN_NETWORK for row in rows
            }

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
                "SELECT * FROM usage WHERE download_id = ? ORDER BY day, network_id",
                (download_id,),
            )
            return [
                Usage(
                    row["network_id"],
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
