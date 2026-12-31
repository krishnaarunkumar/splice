"""The `splice replace-link` command: give a download a new link to the same file."""

from downloader.engine.actions import hold_or_refuse, open_store, replace_link
from downloader.engine.command import exit_code_of, run_async
from downloader.engine.local import LocalSystem
from downloader.engine.models import Limits
from downloader.engine.states import DownloadState
from downloader.netif.source import Platform


def _say(text: str) -> None:
    print(text, flush=True)


async def _replace(
    platform: Platform, local: LocalSystem, download_id: int, url: str
) -> None:
    async with open_store(local) as store:
        # Before the lock, so that an unknown ID leaves no lock file.
        await store.get(download_id)
        async with hold_or_refuse(local, download_id):
            _say("Checking the new link...")
            await replace_link(
                platform, store, download_id, url, limits=Limits(), tell=_say
            )
            state = (await store.get(download_id)).state
    _say(f"Download {download_id} has a new link.")
    again = "retry" if state is DownloadState.FAILED else "resume"
    _say(f"Continue with `splice {again} {download_id}`.")


def run_replace_link(
    platform: Platform, local: LocalSystem, download_id: int, url: str
) -> int:
    return exit_code_of(
        lambda: run_async(_replace(platform, local, download_id, url)), download_id
    )
