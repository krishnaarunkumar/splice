"""What can be done with a recorded download, for the commands and the manager.

Nothing here prints or asks. Unless a function says otherwise, the caller holds the
lock of the download, so that no other program changes it meanwhile.
"""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from downloader.engine.downloader import (
    LinkRefusedError,
    failed_networks_text,
    has_ranges,
    is_downloadable,
    only_networks,
    retry_text,
)
from downloader.engine.local import LocalSystem
from downloader.engine.models import DownloadError, ErrorCode, Limits
from downloader.engine.resume import accept_new_link, was_moved
from downloader.engine.states import DownloadState, can_change
from downloader.engine.storage import (
    PartCheck,
    delete_part,
    look_at_part,
    remove_placeholder,
)
from downloader.netif.source import Platform
from downloader.probe.checker import check_link
from downloader.probe.headers import clean
from downloader.probe.verdict import downgrade_warning
from downloader.store.database import DATABASE_NAME, open_database
from downloader.store.downloads import DownloadStore
from downloader.store.locks import hold, pause_interrupted
from downloader.store.models import DownloadRecord, PartRecord

# `remove` only forgets downloads. It never touches a downloaded file.
FINISHED = frozenset({DownloadState.COMPLETED, DownloadState.CANCELLED})


@asynccontextmanager
async def open_store(local: LocalSystem) -> AsyncIterator[DownloadStore]:
    async with open_database(local.state_folder / DATABASE_NAME) as database:
        store = DownloadStore(database)
        await pause_interrupted(store, local.locks)
        yield store


@asynccontextmanager
async def hold_or_refuse(local: LocalSystem, download_id: int) -> AsyncIterator[None]:
    """Take the lock of a download for as long as the block runs."""
    async with hold(local.locks, download_id) as held:
        if not held:
            raise DownloadError(
                f"Download {download_id} is running in another terminal or in the "
                "dashboard.",
                ErrorCode.IN_USE,
            )
        yield


# --- resume and retry ---------------------------------------------------------------


def check_can_continue(download_id: int, state: DownloadState, *, retry: bool) -> None:
    right = (
        {DownloadState.FAILED, DownloadState.CANCELLED}
        if retry
        else {DownloadState.PAUSED, DownloadState.QUEUED}
    )
    if state in right:
        return
    if state is DownloadState.COMPLETED:
        raise DownloadError(
            f"Download {download_id} is already complete.", ErrorCode.ALREADY_COMPLETE
        )
    raise DownloadError(
        f"Download {download_id} is {state}.",
        ErrorCode.USE_RESUME if retry else ErrorCode.USE_RETRY,
    )


async def queue_again(
    platform: Platform,
    store: DownloadStore,
    download_id: int,
    *,
    retry: bool,
    networks: tuple[str, ...] | None = None,
) -> DownloadRecord:
    """`networks` replaces the earlier choice. Empty means every network."""
    state = (await store.get(download_id)).state
    check_can_continue(download_id, state, retry=retry)
    if networks is not None:
        await _change_networks(platform, store, download_id, networks)
    if state is not DownloadState.QUEUED:
        await store.change_state(download_id, DownloadState.QUEUED)
    return await store.get(download_id)


async def _change_networks(
    platform: Platform,
    store: DownloadStore,
    download_id: int,
    networks: tuple[str, ...],
) -> None:
    if networks:
        # Before anything is changed, so that a wrong name does no harm.
        found = await platform.network_source.list_interfaces()
        if not any(interface.name in networks for interface in found):
            raise DownloadError(
                f"Not connected: {', '.join(networks)}.", ErrorCode.NOT_CONNECTED
            )
    await store.set_networks(download_id, networks or None)


# --- cancel -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class OldFile:
    """The unfinished file that cancel or a restart would delete."""

    path: Path
    check: PartCheck
    saved: int


async def find_old_file(store: DownloadStore, record: DownloadRecord) -> OldFile | None:
    if record.part is None:
        return None
    path, inode = record.part.path, record.part.inode
    check = await asyncio.to_thread(look_at_part, path, inode)
    return OldFile(path, check, (await store.saved_bytes()).get(record.id, 0))


async def check_can_cancel(record: DownloadRecord) -> None:
    if record.state is DownloadState.COMPLETED:
        raise DownloadError(
            f"Download {record.id} is complete, so there is nothing to cancel.",
            ErrorCode.ALREADY_COMPLETE,
        )
    if not can_change(record.state, DownloadState.CANCELLED):
        raise DownloadError(
            f"Download {record.id} is already {record.state}.",
            ErrorCode.ALREADY_CANCELLED,
        )
    await refuse_if_moved(record)


async def refuse_if_moved(record: DownloadRecord) -> None:
    """A kill just before the end can leave a finished file with an old record."""
    part, final_path = record.part, record.final_path
    if part is None or final_path is None:
        return
    if await asyncio.to_thread(was_moved, part, final_path):
        raise DownloadError(
            f"The file is already complete: {clean(str(final_path))}.",
            ErrorCode.RECORD_IS_OLD,
        )


async def cancel(
    store: DownloadStore, download_id: int, *, delete_replaced: bool
) -> Path | None:
    """Call it after the user agreed. Gives the path of a file that was kept, because
    it may be another one."""
    record = await store.get(download_id)
    await check_can_cancel(record)
    kept = None
    if part := record.part:
        found = await asyncio.to_thread(
            delete_part, part.path, part.inode, even_if_replaced=delete_replaced
        )
        if found is PartCheck.REPLACED and not delete_replaced:
            kept = part.path
        if record.final_path is not None:
            await asyncio.to_thread(remove_placeholder, record.final_path)
    # After the file, because a file that no record knows would be left forever.
    await store.cancel(download_id)
    return kept


# --- remove -------------------------------------------------------------------------


async def remove(store: DownloadStore, download_id: int) -> DownloadRecord:
    """Take a download off the list. Gives the record that it had."""
    record = await store.get(download_id)
    if record.state not in FINISHED and record.part is not None:
        # Even if the file is missing: its drive may only be disconnected.
        raise DownloadError(
            f"Download {record.id} is {record.state} and still has an unfinished "
            f"file: {clean(str(record.part.path))}",
            ErrorCode.MUST_CANCEL,
        )
    await store.remove(download_id)
    return record


# --- replace the link ---------------------------------------------------------------


def _part_to_continue(record: DownloadRecord) -> PartRecord:
    if record.state is DownloadState.COMPLETED:
        raise DownloadError(
            f"Download {record.id} is already complete.", ErrorCode.ALREADY_COMPLETE
        )
    if record.part is None or record.part.piece_size is None:
        raise DownloadError(
            f"Download {record.id} has nothing that a new link could continue.",
            ErrorCode.NOTHING_TO_CONTINUE,
        )
    return record.part


async def replace_link(
    platform: Platform,
    store: DownloadStore,
    download_id: int,
    url: str,
    *,
    limits: Limits,
    tell: Callable[[str], None],
) -> None:
    """The new link is saved only if it gives the same file. The part file and the
    state are not touched."""
    record = await store.get(download_id)
    part, request = _part_to_continue(record), record.request
    if request.networks is not None:
        platform = only_networks(platform, request.networks)
    report = await check_link(
        platform,
        url,
        limits=limits.link_check,
        on_retry=lambda retry: tell(f"  {retry_text(retry)}"),
    )
    if report.downgraded:
        known = request.checksum is not None
        tell(f"Warning: {downgrade_warning(has_checksum=known)}")
    if failed := failed_networks_text(report):
        tell(failed)
    if not is_downloadable(report) or report.url is None:
        raise LinkRefusedError(report)
    checks = [check for check in report.checks if has_ranges(check)]
    version, warning = accept_new_link(part.version, checks, request.checksum)
    await store.replace_link(download_id, report.url, version)
    if warning:
        tell(f"Warning: {warning}")
