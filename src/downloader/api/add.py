"""`splice add`: give a download to the server that is already running.

It uses the same requests as the page, with a login of its own that ends at once. So the
server needs no second way in.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from http import HTTPMethod
from pathlib import Path
from typing import Any

import aiohttp

from downloader.api.access import COOKIE
from downloader.api.server import ADDRESS, ServerError, running_port
from downloader.engine.actions import open_store
from downloader.engine.command import exit_code_of, run_async
from downloader.engine.local import LocalSystem
from downloader.engine.models import Checksum

_SECONDS = 15


@dataclass(frozen=True, slots=True)
class AddRequest:
    """None means what the settings of the server say."""

    url: str
    folder: Path | None = None
    networks: tuple[str, ...] | None = None
    checksum: Checksum | None = None

    def body(self) -> dict[str, Any]:
        body: dict[str, Any] = {"url": self.url, "networks": self.networks}
        if self.folder is not None:
            # The server has another current folder than this terminal.
            body["folder"] = str(self.folder.absolute())
        if self.checksum is not None:
            body["checksum"] = f"{self.checksum.algorithm}:{self.checksum.digest}"
        return body


@asynccontextmanager
async def _logged_in(local: LocalSystem) -> AsyncIterator[aiohttp.ClientSession]:
    port = await running_port(local)
    async with open_store(local) as store:
        cookie = await store.logins.new_session()
        address = f"http://{ADDRESS}:{port}"
        try:
            async with aiohttp.ClientSession(
                address,
                headers={"Origin": address, "Cookie": f"{COOKIE}={cookie}"},
                timeout=aiohttp.ClientTimeout(total=_SECONDS),
            ) as session:
                yield session
        finally:
            # This cookie was only for one request.
            if browser := await store.logins.browser_of(cookie):
                await store.logins.log_out(browser)


async def add_download(local: LocalSystem, request: AddRequest) -> int:
    """The number of the new download. It starts at once, or waits for its turn."""
    async with _logged_in(local) as session:
        try:
            async with session.request(
                HTTPMethod.POST, "/api/downloads", json=request.body()
            ) as reply:
                answer = await reply.json()
        except (aiohttp.ClientError, TimeoutError, ValueError) as error:
            raise ServerError(
                "Splice does not answer. `splice list` shows if the download was added."
            ) from error
    if refused := answer.get("error"):
        texts = (refused["message"], refused["action"])
        raise ServerError(" ".join(filter(None, texts)))
    number: int = answer["id"]
    return number


async def _add(local: LocalSystem, request: AddRequest) -> None:
    number = await add_download(local, request)
    print(f"Download {number} was added. Watch it in the dashboard.")


def run_add(local: LocalSystem, request: AddRequest) -> int:
    """Exit code 0 means that the server took it, not that it is complete."""
    return exit_code_of(lambda: run_async(_add(local, request)))
