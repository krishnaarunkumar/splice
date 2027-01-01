"""`splice list`, `cancel`, `resume` and `retry`, as the user sees them."""

import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path

import pytest
from engine_fakes import FileServer, random_file
from link_fakes import networks, serve

from downloader.cli import build_parser, main
from downloader.engine.command import run_get
from downloader.engine.local import LocalSystem
from downloader.engine.local_linux import linux_system
from downloader.engine.manage import (
    ask_user,
    run_cancel,
    run_continue,
    run_list,
    run_remove,
    run_remove_finished,
)
from downloader.engine.models import DownloadRequest, FileVersion
from downloader.engine.states import DownloadState
from downloader.netif.models import NetworkInterface, NetworkType
from downloader.store.database import DATABASE_NAME, open_database
from downloader.store.downloads import DownloadStore
from downloader.store.models import DownloadRecord, PartRecord, Usage

URL = "https://example.com/file.bin?token=hidden"
S = DownloadState


@pytest.fixture
def local(tmp_path: Path) -> LocalSystem:
    return linux_system(tmp_path / "state")


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "files").mkdir()
    return tmp_path / "files"


async def _add(local: LocalSystem, folder: Path, *states: DownloadState) -> int:
    async with open_database(local.state_folder / DATABASE_NAME) as database:
        store = DownloadStore(database)
        number = (await store.add(DownloadRequest(URL, folder))).id
        path = folder / f"file{number}.bin.part"
        path.write_bytes(bytes(1000))
        version = FileVersion(1000, '"v1"', None)
        inode = path.stat().st_ino
        await store.set_part(
            number, PartRecord(path, inode, f"file{number}.bin", version, 100)
        )
        wifi = NetworkInterface("wlan0", "10.0.0.5", None, NetworkType.WIFI)
        network = await store.networks.remember(wifi)
        usage = Usage(
            network.id,
            date(2026, 12, 30),
            bytes_used=300,
            saved_bytes=200,
        )
        await store.save_progress(number, {0: network.id, 1: network.id}, [usage])
        for state in states:
            await store.change_state(
                number, state, "It broke." if state is S.FAILED else None
            )
        return number


def add(local: LocalSystem, folder: Path, *states: DownloadState) -> int:
    return asyncio.run(_add(local, folder, *states))


def record_of(local: LocalSystem, number: int) -> DownloadRecord:
    async def read() -> DownloadRecord:
        async with open_database(local.state_folder / DATABASE_NAME) as database:
            return await DownloadStore(database).get(number)

    return asyncio.run(read())


class Answer:
    def __init__(self, yes: bool) -> None:
        self.yes = yes
        self.questions: list[str] = []

    def __call__(self, question: str) -> bool:
        self.questions.append(question)
        return self.yes


def never(question: str) -> bool:
    pytest.fail(f"must not ask: {question}")


def test_cancel_asks_first(
    local: LocalSystem, folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    number = add(local, folder, S.PAUSED)
    part = folder / "file1.bin.part"
    no, yes = Answer(False), Answer(True)
    assert run_cancel(local, number, yes=False, ask=no) == 1
    assert part.exists()
    assert record_of(local, number).state is S.PAUSED
    assert "Nothing was changed" in capsys.readouterr().out
    assert str(part) in no.questions[0]
    assert "200 bytes" in no.questions[0]

    assert run_cancel(local, number, yes=False, ask=yes) == 0
    assert not part.exists()
    record = record_of(local, number)
    assert (record.state, record.part) == (S.CANCELLED, None)
    assert run_cancel(local, number, yes=False, ask=never) == 1
    assert "already cancelled" in capsys.readouterr().err


def test_cancel_with_yes_does_not_ask(local: LocalSystem, folder: Path) -> None:
    number = add(local, folder, S.FAILED)
    assert run_cancel(local, number, yes=True, ask=never) == 0
    assert list(folder.iterdir()) == []


def replace_part(folder: Path) -> Path:
    part = folder / "file1.bin.part"
    other = folder / "other"
    other.write_text("mine")
    other.rename(part)
    return part


def test_cancel_with_yes_keeps_a_file_that_may_be_another(
    local: LocalSystem, folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    number = add(local, folder, S.PAUSED)
    part = replace_part(folder)
    assert run_cancel(local, number, yes=True, ask=never) == 0
    assert part.read_text() == "mine"
    assert f"Kept, because it may be another file: {part}" in capsys.readouterr().out


def test_cancel_can_delete_it_if_the_user_was_told(
    local: LocalSystem, folder: Path
) -> None:
    number = add(local, folder, S.PAUSED)
    part = replace_part(folder)
    answer = Answer(True)
    assert run_cancel(local, number, yes=False, ask=answer) == 0
    assert "may be another file" in answer.questions[0]
    assert not part.exists()


def test_cancel_without_a_file_does_not_ask(local: LocalSystem, folder: Path) -> None:
    number = add(local, folder, S.PAUSED)
    (folder / "file1.bin.part").unlink()
    assert run_cancel(local, number, yes=False, ask=never) == 0


@pytest.mark.parametrize("command", ["cancel", "resume", "restart"])
def test_running_download_is_left_alone(
    local: LocalSystem, folder: Path, command: str, capsys: pytest.CaptureFixture[str]
) -> None:
    number = add(local, folder, S.CHECKING)
    lock = local.locks.try_lock(number)
    assert lock is not None
    try:
        if command == "cancel":
            code = run_cancel(local, number, yes=True, ask=never)
        else:
            code = run_continue(
                networks(1),
                local,
                number,
                retry=False,
                restart=command == "restart",
                ask=never,
            )
    finally:
        lock.release()
    assert code == 1
    assert "running in another terminal" in capsys.readouterr().err
    assert record_of(local, number).state is S.CHECKING
    assert (folder / "file1.bin.part").exists()


@pytest.mark.parametrize(
    ("states", "retry", "expected"),
    [
        ([S.FAILED], False, "is failed. Use `splice retry 1`"),
        ([S.PAUSED], True, "is paused. Use `splice resume 1`"),
        ([S.CHECKING, S.DOWNLOADING, S.COMPLETED], False, "already complete"),
        ([S.CHECKING, S.DOWNLOADING, S.COMPLETED], True, "already complete"),
    ],
)
def test_wrong_command_names_the_right_one(
    local: LocalSystem,
    folder: Path,
    states: list[DownloadState],
    retry: bool,
    expected: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    number = add(local, folder, *states)
    assert run_continue(networks(1), local, number, retry=retry) == 1
    assert expected in capsys.readouterr().err


def test_unknown_id(local: LocalSystem, capsys: pytest.CaptureFixture[str]) -> None:
    assert run_cancel(local, 7, yes=True) == 1
    assert run_continue(networks(1), local, 7, retry=False) == 1
    assert capsys.readouterr().err.count("no download with the ID 7") == 2
    assert not (local.state_folder / "locks" / "7.lock").exists()


def test_restart_asks_and_no_changes_nothing(local: LocalSystem, folder: Path) -> None:
    number = add(local, folder, S.PAUSED)
    answer = Answer(False)
    code = run_continue(
        networks(1), local, number, retry=False, restart=True, ask=answer
    )
    assert (code, len(answer.questions)) == (1, 1)
    assert (folder / "file1.bin.part").exists()
    assert record_of(local, number).state is S.PAUSED


def test_list(
    local: LocalSystem, folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_list(local) == 0
    assert "No downloads yet" in capsys.readouterr().out
    add(local, folder, S.FAILED)
    # Its program was killed, because nobody holds the lock.
    add(local, folder, S.CHECKING, S.DOWNLOADING)
    run_cancel(local, add(local, folder), yes=True)
    capsys.readouterr()
    assert run_list(local) == 0
    output = capsys.readouterr().out
    assert [" ".join(line.split()) for line in output.splitlines()] == [
        "ID STATE DONE FILE",
        f"1 failed 20% of 1000 bytes {folder}/file1.bin.part",
        "It broke.",
        f"2 paused 20% of 1000 bytes {folder}/file2.bin.part",
        "3 cancelled - https://example.com/file.bin?...",
    ]
    assert "hidden" not in output


@pytest.fixture
async def link() -> AsyncIterator[tuple[str, FileServer]]:
    server = FileServer(random_file())
    async with serve(server.handle) as base:
        yield f"{base}/f.bin?token=hidden", server


async def test_cancelled_download_can_be_retried(
    local: LocalSystem,
    folder: Path,
    link: tuple[str, FileServer],
    capsys: pytest.CaptureFixture[str],
) -> None:
    url, server = link
    server.etag, first = '"v1"', True

    async def trick(request: object, _: int) -> None:
        nonlocal first
        if first and len(server.requests) > 5:
            first, server.etag = False, '"v2"'

    server.trick = trick
    request = DownloadRequest(url, folder)
    assert await asyncio.to_thread(run_get, networks(1), local, request) == 1
    output = capsys.readouterr()
    assert "Try again: `splice retry 1`" in output.out

    def retry() -> int:
        return run_continue(networks(1), local, 1, retry=True, ask=never)

    # The remote file really changed, so this is refused and becomes paused.
    assert await asyncio.to_thread(retry) == 1
    assert "`splice resume 1 --restart`" in capsys.readouterr().err
    assert await asyncio.to_thread(run_cancel, local, 1, yes=True) == 0
    assert await asyncio.to_thread(retry) == 0
    assert (folder / "f.bin").read_bytes() == server.data
    output = capsys.readouterr()
    assert "Saved: " in output.out
    assert "hidden" not in output.out + output.err


@pytest.mark.parametrize(
    ("typed", "expected"), [("y", True), ("YES", True), ("", False), ("no", False)]
)
def test_only_a_clear_yes_counts(
    typed: str, expected: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("builtins.input", lambda _: typed)
    assert ask_user("Delete?") is expected


def test_no_terminal_means_no(monkeypatch: pytest.MonkeyPatch) -> None:
    def closed(_: str) -> str:
        raise EOFError

    monkeypatch.setattr("builtins.input", closed)
    assert ask_user("Delete?") is False


def test_closed_pipe_gives_no_traceback(tmp_path: Path) -> None:
    reading, writing = os.pipe()
    os.close(reading)
    try:
        done = subprocess.run(
            [sys.executable, "-m", "downloader", "list"],
            env={**os.environ, "XDG_STATE_HOME": str(tmp_path)},
            stdout=writing,
            stderr=subprocess.PIPE,
        )
    finally:
        os.close(writing)
    assert (done.returncode, done.stderr) == (1, b"")


def test_options(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    args = build_parser().parse_args(["resume", "3", "--networks", "all"])
    assert args.networks == ()
    args = build_parser().parse_args(["retry", "3", "--networks", "wlan0,usb0"])
    assert args.networks == ("wlan0", "usb0")
    args = build_parser().parse_args(["resume", "3", "--same-file"])
    assert args.networks is None
    assert (args.id, args.same_file, args.restart, args.yes) == (3, True, False, False)
    with pytest.raises(SystemExit):
        build_parser().parse_args(["retry", "3", "--same-file", "--restart"])
    with pytest.raises(SystemExit):
        build_parser().parse_args(["cancel", "three"])
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    assert main(["cancel", "3", "--yes"]) == 1
    assert main(["list"]) == 0
    assert "No downloads yet" in capsys.readouterr().out


def ids(local: LocalSystem) -> list[int]:
    async def read() -> list[int]:
        async with open_database(local.state_folder / DATABASE_NAME) as database:
            return [item.id for item in await DownloadStore(database).list_all()]

    return asyncio.run(read())


def used(local: LocalSystem) -> dict[str, int]:
    async def read() -> dict[str, int]:
        async with open_database(local.state_folder / DATABASE_NAME) as database:
            store = DownloadStore(database)
            names = await store.networks.all()
            usage = await store.used_on(date(2026, 12, 30))
            return {names[number].name: count for number, count in usage.items()}

    return asyncio.run(read())


def add_completed(local: LocalSystem, folder: Path) -> tuple[int, Path]:
    """Like a real one: the part file has become the final file."""
    number = add(local, folder, S.CHECKING, S.DOWNLOADING)
    final = folder / f"file{number}.bin"
    (folder / f"file{number}.bin.part").rename(final)

    async def finish() -> None:
        async with open_database(local.state_folder / DATABASE_NAME) as database:
            store = DownloadStore(database)
            await store.set_final_path(number, final, None)
            await store.complete(number)

    asyncio.run(finish())
    return number, final


def test_remove_keeps_the_file_and_the_used_data(
    local: LocalSystem, folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    number, final = add_completed(local, folder)
    before = used(local)
    assert run_remove(local, number) == 0
    assert f"The file is kept: {final}" in capsys.readouterr().out
    assert final.read_bytes() == bytes(1000)
    assert ids(local) == []
    assert used(local) == before == {"wlan0": 300}
    assert run_remove(local, number) == 1
    assert "no download with the ID 1" in capsys.readouterr().err


def test_remove_does_not_claim_that_a_missing_file_is_kept(
    local: LocalSystem, folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    number, final = add_completed(local, folder)
    final.unlink()
    assert run_remove(local, number) == 0
    output = capsys.readouterr().out
    assert "The file is kept" not in output
    assert "not there now" in output


@pytest.mark.parametrize("states", [[], [S.PAUSED], [S.FAILED]])
@pytest.mark.parametrize("missing", [False, True])
def test_remove_refuses_while_there_is_a_part_file(
    local: LocalSystem,
    folder: Path,
    states: list[DownloadState],
    missing: bool,
    capsys: pytest.CaptureFixture[str],
) -> None:
    number = add(local, folder, *states)
    part = folder / "file1.bin.part"
    if missing:
        # Perhaps on a USB drive that is not connected now.
        part.unlink()
    assert run_remove(local, number) == 1
    assert "Use `splice cancel 1` first" in capsys.readouterr().err
    assert ids(local) == [number]
    assert part.exists() is not missing
    assert run_cancel(local, number, yes=True, ask=never) == 0
    assert run_remove(local, number) == 0


def test_remove_refuses_a_running_download(
    local: LocalSystem, folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    number = add(local, folder, S.CHECKING)
    lock = local.locks.try_lock(number)
    assert lock is not None
    assert run_remove(local, number) == 1
    lock.release()
    assert "running in another terminal" in capsys.readouterr().err
    assert ids(local) == [number]


def test_failed_download_without_a_file_can_be_removed(local: LocalSystem) -> None:
    async def fail() -> None:
        async with open_database(local.state_folder / DATABASE_NAME) as database:
            store = DownloadStore(database)
            number = (await store.add(DownloadRequest(URL, Path("/")))).id
            await store.change_state(number, S.FAILED, "No answer.")

    asyncio.run(fail())
    assert run_remove(local, 1) == 0
    assert ids(local) == []


def test_remove_all_finished(
    local: LocalSystem, folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_remove_finished(local, yes=False, ask=never) == 0
    assert "no completed or cancelled" in capsys.readouterr().out
    finals = [add_completed(local, folder)[1] for _ in range(2)]
    paused, failed = add(local, folder, S.PAUSED), add(local, folder, S.FAILED)
    cancelled = add(local, folder, S.PAUSED)
    run_cancel(local, cancelled, yes=True)
    before = used(local)

    no = Answer(False)
    assert run_remove_finished(local, yes=False, ask=no) == 1
    assert "2 completed and 1 cancelled" in no.questions[0]
    assert "files are kept on the disk" in no.questions[0]
    assert len(ids(local)) == 5

    assert run_remove_finished(local, yes=True, ask=never) == 0
    assert ids(local) == [paused, failed]
    assert all(final.exists() for final in finals)
    assert (folder / f"file{paused}.bin.part").exists()
    assert used(local) == before == {"wlan0": 1500}
    # The numbers of the removed ones stay unused.
    assert add(local, folder) == cancelled + 1


def test_download_that_was_retried_during_the_question_stays(
    local: LocalSystem, folder: Path
) -> None:
    number = add(local, folder)
    run_cancel(local, number, yes=True)

    def retry_meanwhile(_: str) -> bool:
        async def change() -> None:
            async with open_database(local.state_folder / DATABASE_NAME) as database:
                await DownloadStore(database).change_state(number, S.QUEUED)

        asyncio.run(change())
        return True

    assert run_remove_finished(local, yes=False, ask=retry_meanwhile) == 0
    assert ids(local) == [number]


def test_remove_options() -> None:
    args = build_parser().parse_args(["remove", "3"])
    assert (args.id, args.finished) == (3, False)
    args = build_parser().parse_args(["remove", "--finished", "--yes"])
    assert (args.id, args.finished, args.yes) == (None, True, True)
    for wrong in ([], ["3", "--finished"]):
        with pytest.raises(SystemExit):
            build_parser().parse_args(["remove", *wrong])
