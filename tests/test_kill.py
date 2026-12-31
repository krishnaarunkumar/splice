"""Kill real `splice` processes with SIGKILL at random moments, then resume.

After each kill, every recorded piece must be in the file. At the end the SHA-256 must
be right, and no recorded piece may have been downloaded again. The seed is printed; to
repeat the same choices, run: SPLICE_KILL_SEED=<seed> make lab-test
"""

import asyncio
import hashlib
import os
import random
import re
import shutil
import signal
import sqlite3
import sys
import time
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import pytest
from lab_tools import LINK, NAMES, received_bytes

pytestmark = pytest.mark.lab

# How many new pieces to wait for before each kill. 0 means a random moment from the
# start of the program on: imports, database, link check, creating the file.
NEW_PIECES = (0, 0, 1, 1, 2, 3)


@dataclass(frozen=True)
class Saved:
    """What the database says about one download."""

    state: str
    pieces: frozenset[int]
    piece_size: int | None
    size: int | None
    part: Path | None
    final: Path | None

    @property
    def has_all_pieces(self) -> bool:
        if self.size is None or self.piece_size is None:
            return False
        return len(self.pieces) == -(-self.size // self.piece_size)


def path_or_none(value: bytes | None) -> Path | None:
    return None if value is None else Path(os.fsdecode(value))


def read_saved(database: Path, number: int) -> Saved | None:
    """None if the program had not recorded the download yet."""
    try:
        # Read-only, so that the test never repairs what the program has to repair.
        with closing(sqlite3.connect(f"file:{database}?mode=ro", uri=True)) as opened:
            row = opened.execute(
                "SELECT state, piece_size, size, part_path, final_path"
                " FROM downloads WHERE id = ?",
                (number,),
            ).fetchone()
            pieces = opened.execute(
                "SELECT piece_index FROM pieces WHERE download_id = ?", (number,)
            ).fetchall()
    except sqlite3.OperationalError:
        return None
    if row is None:
        return None
    state, piece_size, size, part, final = row
    return Saved(
        state,
        frozenset(index for (index,) in pieces),
        piece_size,
        size,
        path_or_none(part),
        path_or_none(final),
    )


def used_bytes(database: Path) -> dict[str, int]:
    with closing(sqlite3.connect(f"file:{database}?mode=ro", uri=True)) as opened:
        return dict(
            opened.execute(
                "SELECT name, SUM(bytes_used) FROM ("
                "SELECT network_id, bytes_used FROM usage"
                " UNION ALL SELECT network_id, bytes_used FROM removed_usage"
                ") JOIN networks ON id = network_id GROUP BY name"
            ).fetchall()
        )


class Program:
    """Runs `splice` with its own state folder, and remembers when each run began."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self.database = folder / "state" / "splice" / "splice.db"
        self.output = folder / "output.txt"
        self.starts: list[float] = []

    async def start(self, *arguments: str) -> asyncio.subprocess.Process:
        self.starts.append(time.monotonic())
        with self.output.open("wb") as output:
            return await asyncio.create_subprocess_exec(
                sys.executable, "-m", "downloader", *arguments,
                env={**os.environ, "XDG_STATE_HOME": str(self._folder / "state")},
                stdout=output, stderr=output,
            )  # fmt: skip

    async def finish(self, *arguments: str) -> str:
        process = await self.start(*arguments)
        async with asyncio.timeout(60):
            code = await process.wait()
        text = self.output.read_text()
        assert code == 0, text
        return text

    def saved(self, number: int = 1) -> Saved | None:
        return read_saved(self.database, number)

    def saved_after_kill(self, number: int = 1) -> Saved | None:
        """From a copy: SQLite repairs a database when it opens it after a kill, and
        that has to be the work of the next run."""
        copy = self._folder / "copy"
        shutil.rmtree(copy, ignore_errors=True)
        copy.mkdir()
        for name in ("splice.db", "splice.db-wal"):
            if (source := self.database.with_name(name)).exists():
                shutil.copy(source, copy / name)
        return read_saved(copy / "splice.db", number)


async def kill_when(
    process: asyncio.subprocess.Process, ready: Callable[[], bool], delay: float
) -> bool:
    """False if the program had ended by itself."""
    async with asyncio.timeout(30):
        while process.returncode is None and not ready():  # noqa: ASYNC110
            await asyncio.sleep(0.002)
    await asyncio.sleep(delay)
    if process.returncode is None:
        process.kill()
    return await process.wait() == -signal.SIGKILL


def assert_recorded_pieces_are_on_disk(saved: Saved, original: bytes) -> None:
    path = saved.final if saved.state == "completed" else saved.part
    if path is None or saved.piece_size is None:
        assert not saved.pieces
        return
    if not path.exists() and saved.final is not None:
        path = saved.final  # killed between the rename and its record
    data = path.read_bytes()
    for index in saved.pieces:
        place = slice(index * saved.piece_size, (index + 1) * saved.piece_size)
        assert data[place] == original[place], f"piece {index} is not on the disk"


def requested_pieces(lab: Path, start: float, end: float, piece_size: int) -> list[int]:
    """The pieces that a run asked for, from the log of the server."""
    found = re.findall(
        r"GET /files/test.bin bytes=(\d+)-(\d+) \d+ started=([\d.]+)",
        (lab / "http.log").read_text(),
    )
    return [
        int(first) // piece_size
        for first, last, started in found
        # The link check asks for the first byte. That is no piece.
        if last != "0" and start <= float(started) < end
    ]


def new_seed() -> str:
    seed = os.environ.get("SPLICE_KILL_SEED") or str(random.randrange(10**9))
    # Without capture, because the seed is needed most when the test hangs.
    os.write(2, f"\nkill seed: {seed}\n".encode())
    return seed


@pytest.mark.parametrize("batch", range(3))
async def test_kills_at_random_moments(lab: Path, tmp_path: Path, batch: int) -> None:
    choices = random.Random(f"{new_seed()}-{batch}")
    original = (lab / "files" / "test.bin").read_bytes()
    digest = hashlib.sha256(original).hexdigest()
    folder = tmp_path / "files"
    folder.mkdir()
    program = Program(tmp_path)
    before = {name: received_bytes(name) for name in NAMES}
    get = ("get", LINK, "--include-virtual", "--connections", "1",
           "--folder", str(folder), "--checksum", digest)  # fmt: skip
    resume = ("resume", "1", "--include-virtual")

    saved: Saved | None = None
    # What was recorded when each run began.
    recorded: list[frozenset[int]] = []
    kills = 0
    for new in choices.sample(NEW_PIECES, len(NEW_PIECES)):
        already = saved.pieces if saved else frozenset()
        recorded.append(already)
        process = await program.start(*(resume if saved else get))

        def ready(new: int = new, wanted: int = len(already) + new) -> bool:
            now = program.saved()
            return not new or (now is not None and len(now.pieces) >= wanted)

        delay = choices.uniform(0, 0.3 if new else 1.5)
        kills += await kill_when(process, ready, delay)
        saved = program.saved_after_kill()
        if saved is not None:
            assert already <= saved.pieces
            assert_recorded_pieces_are_on_disk(saved, original)
            if saved.state == "completed":
                break
    assert kills >= 3
    assert saved is not None
    if saved.state != "completed":
        recorded.append(saved.pieces)
        assert "Verified: the sha256 checksum is right." in await program.finish(
            *resume
        )
    end = time.monotonic()
    saved = program.saved()
    assert saved is not None
    assert saved.state == "completed"
    assert saved.final is not None
    assert hashlib.sha256(saved.final.read_bytes()).hexdigest() == digest
    # A kill between creating the file and recording it leaves an empty one behind.
    others = [item for item in folder.iterdir() if item != saved.final]
    assert all(item.stat().st_size == 0 for item in others)

    assert saved.piece_size is not None
    assert any(recorded)
    asked = 0
    for start, stop, pieces in zip(
        program.starts, [*program.starts[1:], end], recorded, strict=True
    ):
        requested = requested_pieces(lab, start, stop, saved.piece_size)
        asked += len(requested)
        assert not pieces & set(requested), "a recorded piece was fetched again"
    # Otherwise the check above would prove nothing.
    assert asked >= -(-len(original) // saved.piece_size)

    used = used_bytes(program.database)
    assert sum(used.values()) >= len(original)
    for name, count in used.items():
        assert count <= received_bytes(name) - before[name]
    assert "The file is kept" in await program.finish("remove", "1")
    assert used_bytes(program.database) == used
    assert hashlib.sha256(saved.final.read_bytes()).hexdigest() == digest


async def test_kills_during_the_last_steps(lab: Path, tmp_path: Path) -> None:
    """During the checksum, the rename and the last records, or just after them."""
    choices = random.Random(f"{new_seed()}-last")
    original = (lab / "files" / "test.bin").read_bytes()
    digest = hashlib.sha256(original).hexdigest()
    program = Program(tmp_path)
    states = []
    for number in range(1, 6):
        folder = tmp_path / f"files{number}"
        folder.mkdir()
        process = await program.start(
            "get", LINK, "--include-virtual", "--networks", "fast",
            "--folder", str(folder), "--checksum", digest,
        )  # fmt: skip

        def ready(number: int = number) -> bool:
            now = program.saved(number)
            return now is not None and now.has_all_pieces

        assert await kill_when(process, ready, choices.uniform(0, 0.06))
        saved = program.saved_after_kill(number)
        assert saved is not None
        states.append(saved.state)
        assert_recorded_pieces_are_on_disk(saved, original)
        if saved.state != "completed":
            start = time.monotonic()
            output = await program.finish("resume", str(number), "--include-virtual")
            assert "Verified: the sha256 checksum is right." in output
            assert saved.piece_size is not None
            now = time.monotonic()
            assert requested_pieces(lab, start, now, saved.piece_size) == []
        (only,) = folder.iterdir()
        assert only.name == "test.bin"
        assert hashlib.sha256(only.read_bytes()).hexdigest() == digest
    print("states at the kills:", ", ".join(states))
