"""A kill at every step of finishing. The file is never lost, and gets its right name.

test_kill.py does the same at random moments, in the network lab.
"""

import asyncio
import hashlib
import signal
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest
from engine_fakes import KB, FileServer, random_file
from kill_steps import STEPS
from link_fakes import serve

PROGRAM = Path(__file__).with_name("kill_steps.py")
NAME, SECOND_NAME, PART = "test.bin", "test (1).bin", "test.bin.part"
KILLS = [
    (way, moment, step)
    for way, steps in STEPS.items()
    for step in steps
    for moment in ("before", "after")
]


class Case:
    """One download with its own folder, in processes that are killed."""

    def __init__(self, base: str, home: Path, kill: tuple[str, str, str]) -> None:
        self.url = f"{base}/{NAME}"
        self.folder, self.state = home / "files", home / "state"
        self.folder.mkdir(parents=True)
        self.way, self.moment, self.step = kill

    async def run(self, action: str, *, kill: bool) -> tuple[int, str]:
        process = await asyncio.create_subprocess_exec(
            sys.executable, PROGRAM, action, self.url, self.folder, self.state,
            self.way, self.moment, self.step if kill else "none",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        )  # fmt: skip
        async with asyncio.timeout(60):
            output, _ = await process.communicate()
        assert process.returncode is not None
        return process.returncode, output.decode()

    def names(self) -> set[str]:
        return {item.name for item in self.folder.iterdir()}

    def record(self) -> tuple[str, str | None]:
        with closing(sqlite3.connect(self.state / "splice.db")) as database:
            state, sha256 = database.execute(
                "SELECT state, sha256 FROM downloads"
            ).fetchone()
            return state, sha256


async def finish(case: Case) -> None:
    """Killed once more at the same step, if the resume comes there. Then let it end."""
    for kill in (True, False):
        # Looked at as it is after the kill, before Splice repairs its record.
        if case.record()[0] == "completed":
            return
        code, output = await case.run("resume", kill=kill)
        assert code in ((0, -signal.SIGKILL) if kill else (0,)), output


@pytest.mark.parametrize("user_takes_the_name", [False, True])
@pytest.mark.parametrize(("way", "moment", "step"), KILLS)
async def test_kill_at_every_step(
    tmp_path: Path, way: str, moment: str, step: str, user_takes_the_name: bool
) -> None:
    server = FileServer(random_file(600 * KB))
    digest = hashlib.sha256(server.data).hexdigest()
    async with serve(server.handle) as base:
        case = Case(base, tmp_path, (way, moment, step))
        code, output = await case.run("get", kill=True)
        assert code == -signal.SIGKILL, output
        # The complete file is always there, under its old name, its new one or both.
        left = case.names()
        assert left in ({PART}, {NAME}, {PART, NAME})
        for name in left:
            assert (case.folder / name).read_bytes() == server.data
        expected, mine = NAME, case.folder / NAME
        inode = None
        if user_takes_the_name and NAME not in left:
            mine.touch()
            expected, inode = SECOND_NAME, mine.stat().st_ino
        server.requests.clear()
        await finish(case)
    # Nothing was downloaded again, and nothing is left over.
    assert server.requests == []
    assert case.names() == ({expected, NAME} if inode else {NAME})
    assert (case.folder / expected).read_bytes() == server.data
    assert case.record() == ("completed", digest)
    if inode:
        # Empty, but not ours.
        assert (mine.stat().st_size, mine.stat().st_ino) == (0, inode)


@pytest.mark.parametrize("way", list(STEPS))
async def test_no_step_is_forgotten(tmp_path: Path, way: str) -> None:
    """A new step in the engine must also be added to the test above."""
    async with serve(FileServer(random_file(600 * KB)).handle) as base:
        case = Case(base, tmp_path, (way, "before", "none"))
        code, output = await case.run("get", kill=False)
    assert code == 0, output
    lines = output.splitlines()
    found = [line.removeprefix("step: ") for line in lines if line.startswith("step: ")]
    assert tuple(found) == STEPS[way]
    assert case.names() == {NAME}
