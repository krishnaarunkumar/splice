"""The `splice replace-link` command: give a download a new link to the same file."""

from downloader.engine.command import (
    exit_code_of,
    hold_or_refuse,
    open_store,
    run_async,
)
from downloader.engine.downloader import (
    LinkRefusedError,
    failed_networks_text,
    has_ranges,
    is_downloadable,
    only_networks,
    retry_text,
)
from downloader.engine.local import LocalSystem
from downloader.engine.models import DownloadError, Limits
from downloader.engine.resume import accept_new_link
from downloader.engine.states import DownloadState
from downloader.netif.source import Platform
from downloader.probe.checker import check_link
from downloader.probe.verdict import downgrade_warning
from downloader.store.models import DownloadRecord, PartRecord


def _part_to_continue(record: DownloadRecord) -> PartRecord:
    if record.state is DownloadState.COMPLETED:
        raise DownloadError(f"Download {record.id} is already complete.")
    if record.part is None or record.part.piece_size is None:
        raise DownloadError(
            f"Download {record.id} has nothing that a new link could continue. "
            "Use `splice get` with the new link."
        )
    return record.part


async def replace_link(
    platform: Platform, local: LocalSystem, download_id: int, url: str
) -> None:
    """The new link is saved only if it gives the same file. The part file and the
    state are not touched."""
    async with open_store(local) as store:
        await store.get(download_id)
        async with hold_or_refuse(local, download_id):
            record = await store.get(download_id)
            part, request = _part_to_continue(record), record.request
            if request.networks is not None:
                platform = only_networks(platform, request.networks)
            print("Checking the new link...", flush=True)
            report = await check_link(
                platform,
                url,
                limits=Limits().link_check,
                on_retry=lambda retry: print(f"  {retry_text(retry)}", flush=True),
            )
            if report.downgraded:
                known = request.checksum is not None
                print(f"Warning: {downgrade_warning(has_checksum=known)}")
            if failed := failed_networks_text(report):
                print(failed)
            if not is_downloadable(report) or report.url is None:
                raise LinkRefusedError(report)
            checks = [check for check in report.checks if has_ranges(check)]
            version, warning = accept_new_link(part.version, checks, request.checksum)
            await store.replace_link(download_id, report.url, version)
    if warning:
        print(f"Warning: {warning}")
    print(f"Download {download_id} has a new link.")
    again = "retry" if record.state is DownloadState.FAILED else "resume"
    print(f"Continue with `splice {again} {download_id}`.")


def run_replace_link(
    platform: Platform, local: LocalSystem, download_id: int, url: str
) -> int:
    return exit_code_of(
        lambda: run_async(replace_link(platform, local, download_id, url))
    )
