"""The commands for recorded downloads: `list`, `cancel`, `remove`, `resume` and
`retry`."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from downloader.engine.command import (
    check_can_continue,
    continue_file,
    exit_code_of,
    format_size,
    hold_or_refuse,
    open_store,
    run_async,
)
from downloader.engine.local import LocalSystem
from downloader.engine.models import DownloadError
from downloader.engine.resume import ResumeOptions, was_moved
from downloader.engine.states import DownloadState, can_change
from downloader.engine.storage import (
    PartCheck,
    delete_part,
    look_at_part,
    remove_placeholder,
)
from downloader.netif.source import Platform
from downloader.probe.headers import clean, redact_url
from downloader.store.downloads import DownloadStore
from downloader.store.models import DownloadRecord

Ask = Callable[[str], bool]


def ask_user(question: str) -> bool:
    """Only a clear yes counts. Without a terminal there is no answer, so no."""
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        print()
        return False


def _place(record: DownloadRecord) -> str:
    """The file, or the link while there is no file. Never a query string."""
    if record.state is DownloadState.COMPLETED and record.final_path is not None:
        return clean(str(record.final_path))
    if record.part is not None:
        return clean(str(record.part.path))
    return clean(redact_url(record.request.url))


def _amount(record: DownloadRecord, saved: int) -> str:
    size = record.part.version.size if record.part else None
    if record.state is DownloadState.COMPLETED:
        return f"100% of {format_size(size if size is not None else saved)}"
    if not size:
        return "-"
    # Rounded down, so that 100% really means everything.
    return f"{saved * 100 // size}% of {format_size(size)}"


def format_list(records: list[DownloadRecord], saved: dict[int, int]) -> list[str]:
    if not records:
        return ["No downloads yet. Start one with `splice get`."]
    rows = [("ID", "STATE", "DONE", "FILE")]
    rows += [
        (str(item.id), item.state, _amount(item, saved.get(item.id, 0)), _place(item))
        for item in records
    ]
    widths = [max(len(row[column]) for row in rows) for column in range(3)]
    lines = [
        "  ".join([*(row[column].ljust(widths[column]) for column in range(3)), row[3]])
        for row in rows
    ]
    for index in range(len(records), 0, -1):
        if error := records[index - 1].error:
            reason = clean(error.splitlines()[0])
            lines.insert(index + 1, f"{' ' * (widths[0] + 2)}{reason}")
    return lines


async def _show_list(local: LocalSystem) -> None:
    async with open_store(local) as store:
        records, saved = await store.list_all(), await store.saved_bytes()
    print("\n".join(format_list(records, saved)))


def run_list(local: LocalSystem) -> int:
    return exit_code_of(lambda: run_async(_show_list(local)))


@dataclass(frozen=True, slots=True)
class _OldFile:
    path: Path
    check: PartCheck
    saved: int

    def question(self) -> str:
        lines = [f"This deletes the unfinished file: {clean(str(self.path))}"]
        if self.check is PartCheck.REPLACED:
            lines.append(
                "Warning: its inode number is different, so it may be another file "
                "that only has the same name."
            )
        lines.append(f"{format_size(self.saved)} of it are already downloaded. Delete?")
        return "\n".join(lines)


async def _find_old_file(store: DownloadStore, record: DownloadRecord) -> _OldFile:
    assert record.part is not None
    path, inode = record.part.path, record.part.inode
    check = await asyncio.to_thread(look_at_part, path, inode)
    return _OldFile(path, check, (await store.saved_bytes()).get(record.id, 0))


def _user_agrees(old: _OldFile | None, *, yes: bool, ask: Ask) -> bool:
    if old is None or old.check is PartCheck.MISSING or yes:
        return True
    if ask(old.question()):
        return True
    print("Nothing was changed.")
    return False


# The question is asked between two short runs of the event loop, because waiting for
# the keyboard would block it. The second run checks everything again.


async def _before_cancel(local: LocalSystem, download_id: int) -> _OldFile | None:
    async with open_store(local) as store:
        await store.get(download_id)
        async with hold_or_refuse(local, download_id):
            record = await store.get(download_id)
            _check_can_cancel(record)
            await _refuse_if_moved(record)
            return await _find_old_file(store, record) if record.part else None


def _check_can_cancel(record: DownloadRecord) -> None:
    if record.state is DownloadState.COMPLETED:
        raise DownloadError(
            f"Download {record.id} is complete, so there is nothing to cancel."
        )
    if not can_change(record.state, DownloadState.CANCELLED):
        raise DownloadError(f"Download {record.id} is already {record.state}.")


async def _refuse_if_moved(record: DownloadRecord) -> None:
    """A kill just before the end can leave a finished file with an old record."""
    part, final_path = record.part, record.final_path
    if part is None or final_path is None:
        return
    if await asyncio.to_thread(was_moved, part, final_path):
        raise DownloadError(
            f"The file is already complete: {clean(str(final_path))}. "
            f"`splice resume {record.id}` corrects the record."
        )


async def _cancel(local: LocalSystem, download_id: int, *, asked: bool) -> None:
    async with open_store(local) as store, hold_or_refuse(local, download_id):
        record = await store.get(download_id)
        _check_can_cancel(record)
        await _refuse_if_moved(record)
        kept = None
        if part := record.part:
            found = await asyncio.to_thread(
                delete_part, part.path, part.inode, even_if_replaced=asked
            )
            if found is PartCheck.REPLACED and not asked:
                kept = part.path
            if record.final_path is not None:
                await asyncio.to_thread(remove_placeholder, record.final_path)
        # After the file, because a file that no record knows would be left forever.
        await store.cancel(download_id)
    print(f"Download {download_id} is cancelled.")
    if kept is not None:
        print(f"Kept, because it may be another file: {clean(str(kept))}")


def run_cancel(
    local: LocalSystem, download_id: int, *, yes: bool, ask: Ask = ask_user
) -> int:
    agreed = False

    def action() -> None:
        nonlocal agreed
        old = run_async(_before_cancel(local, download_id))
        agreed = _user_agrees(old, yes=yes, ask=ask)
        if agreed:
            # --yes agrees to delete our file, not one that replaced it.
            told = old is not None and old.check is PartCheck.REPLACED and not yes
            run_async(_cancel(local, download_id, asked=told))

    return exit_code_of(action) or (0 if agreed else 1)


async def _before_restart(
    local: LocalSystem, download_id: int, *, retry: bool
) -> _OldFile | None:
    async with open_store(local) as store:
        await store.get(download_id)
        async with hold_or_refuse(local, download_id):
            record = await store.get(download_id)
            check_can_continue(download_id, record.state, retry=retry)
            await _refuse_if_moved(record)
            return await _find_old_file(store, record) if record.part else None


def run_continue(
    platform: Platform,
    local: LocalSystem,
    download_id: int,
    *,
    retry: bool,
    same_file: bool = False,
    restart: bool = False,
    yes: bool = False,
    networks: tuple[str, ...] | None = None,
    ask: Ask = ask_user,
) -> int:
    agreed = True

    def action() -> None:
        nonlocal agreed
        options = ResumeOptions(same_file=same_file)
        if restart:
            old = run_async(_before_restart(local, download_id, retry=retry))
            agreed = _user_agrees(old, yes=yes, ask=ask)
            told = old is not None and old.check is PartCheck.REPLACED and not yes
            options = ResumeOptions(restart=True, delete_replaced=told)
        if agreed:
            run_async(
                continue_file(
                    platform,
                    local,
                    download_id,
                    options,
                    retry=retry,
                    networks=networks,
                )
            )

    return exit_code_of(action) or (0 if agreed else 1)


# `remove` only forgets downloads. No code below touches a downloaded file.
_FINISHED = frozenset({DownloadState.COMPLETED, DownloadState.CANCELLED})


def _check_can_remove(record: DownloadRecord) -> None:
    if record.state in _FINISHED or record.part is None:
        return
    # Even if the file is missing: its drive may only be disconnected.
    raise DownloadError(
        f"Download {record.id} is {record.state} and still has an unfinished file: "
        f"{clean(str(record.part.path))}\nUse `splice cancel {record.id}` first."
    )


def _about_the_file(record: DownloadRecord, *, exists: bool) -> str:
    if record.state is not DownloadState.COMPLETED or record.final_path is None:
        return ""
    path = clean(str(record.final_path))
    if exists:
        return f" The file is kept: {path}"
    return f" Its file was not deleted by Splice, but it is not there now: {path}"


async def _remove(store: DownloadStore, local: LocalSystem, download_id: int) -> None:
    await store.get(download_id)
    async with hold_or_refuse(local, download_id):
        record = await store.get(download_id)
        _check_can_remove(record)
        path = record.final_path
        exists = path is not None and await asyncio.to_thread(path.exists)
        await store.remove(download_id)
    about = _about_the_file(record, exists=exists)
    print(f"Download {download_id} is removed from the list.{about}")


async def _remove_one(local: LocalSystem, download_id: int) -> None:
    async with open_store(local) as store:
        await _remove(store, local, download_id)


def run_remove(local: LocalSystem, download_id: int) -> int:
    return exit_code_of(lambda: run_async(_remove_one(local, download_id)))


async def _finished(local: LocalSystem) -> list[DownloadRecord]:
    async with open_store(local) as store:
        return [item for item in await store.list_all() if item.state in _FINISHED]


async def _remove_all(local: LocalSystem, download_ids: list[int]) -> None:
    """Only those that the user was asked about."""
    async with open_store(local) as store:
        states = {item.id: item.state for item in await store.list_all()}
        for number in download_ids:
            # Somebody may have retried or removed one while the question was open.
            if states.get(number) in _FINISHED:
                await _remove(store, local, number)


def _count_question(records: list[DownloadRecord]) -> str:
    completed = sum(item.state is DownloadState.COMPLETED for item in records)
    cancelled = len(records) - completed
    return (
        f"This removes {completed} completed and {cancelled} cancelled downloads from "
        "the list, with their links.\nThe downloaded files are kept on the disk. "
        "Remove?"
    )


def run_remove_finished(local: LocalSystem, *, yes: bool, ask: Ask = ask_user) -> int:
    agreed = True

    def action() -> None:
        nonlocal agreed
        records = run_async(_finished(local))
        if not records:
            print("There are no completed or cancelled downloads.")
            return
        agreed = yes or ask(_count_question(records))
        if agreed:
            run_async(_remove_all(local, [item.id for item in records]))
        else:
            print("Nothing was changed.")

    return exit_code_of(action) or (0 if agreed else 1)
