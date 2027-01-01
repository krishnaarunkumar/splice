"""Put the parts of the server together, and take them apart in the right order."""

import asyncio
import errno
import socket
from collections.abc import AsyncIterator, Coroutine, Iterator
from contextlib import asynccontextmanager, closing, contextmanager
from dataclasses import dataclass
from importlib.resources.abc import Traversable
from typing import Any

from aiohttp import web

from downloader.api.access import (
    MOST_BYTES,
    MOST_PARSED_BYTES,
    Access,
    add_headers,
    only_allowed,
)
from downloader.api.errors import errors_as_json
from downloader.api.live import LiveConnections
from downloader.api.networks import NetworkWatch
from downloader.api.page import PUBLIC_ROUTES, Pages
from downloader.api.routes import Routes
from downloader.api.static import built_folder, load_static
from downloader.api.updates import LiveUpdates
from downloader.engine.actions import open_store
from downloader.engine.local import LocalSystem
from downloader.engine.manager import DownloadManager, open_manager
from downloader.engine.models import DownloadError, ErrorCode, Limits
from downloader.netif.reachability import DEFAULT_CHECK_URL
from downloader.netif.source import Platform
from downloader.store.downloads import DownloadStore
from downloader.store.locks import SERVER_LOCK, hold

# Not a setting: other computers must never reach the server.
ADDRESS = "127.0.0.1"
PORT_SETTING = "server_port"
# How long requests may still run when the server stops.
_SECONDS_TO_FINISH = 2.0


class ServerError(DownloadError):
    """The server cannot start, or it is not there."""

    code = ErrorCode.SYSTEM


@dataclass(frozen=True, slots=True)
class Server:
    port: int
    store: DownloadStore
    manager: DownloadManager
    live: LiveConnections
    updates: LiveUpdates

    @property
    def address(self) -> str:
        return f"http://{ADDRESS}:{self.port}"


async def login_link(store: DownloadStore, port: int) -> str:
    """A secret for the user's eyes. Never write it to a log."""
    return f"http://{ADDRESS}:{port}/login?token={await store.logins.new_token()}"


@contextmanager
def _listen(port: int) -> Iterator[socket.socket]:
    try:
        # On Linux, this also works while old connections are still closing.
        listening = socket.create_server((ADDRESS, port))
    except OSError as error:
        if error.errno == errno.EADDRINUSE:
            text = f"Port {port} is used by another program. Choose another: --port."
        else:
            text = f"Port {port} cannot be used: {error.strerror}."
        raise ServerError(text) from error
    with closing(listening):
        yield listening


def _build_app(
    access: Access, routes: Routes, pages: Pages, updates: LiveUpdates
) -> web.Application:
    app = web.Application(
        middlewares=[errors_as_json, only_allowed(access, PUBLIC_ROUTES)],
        client_max_size=MOST_BYTES,
    )
    app.on_response_prepare.append(add_headers)
    app.router.add_routes([*pages.table(), *routes.table()])
    app.router.add_get("/api/live", updates.handle, allow_head=False)
    return app


@asynccontextmanager
async def _answering(
    app: web.Application, listening: socket.socket
) -> AsyncIterator[None]:
    # No access log, because it would hold the addresses with their login tokens.
    runner = web.AppRunner(
        app,
        access_log=None,
        shutdown_timeout=_SECONDS_TO_FINISH,
        max_field_size=MOST_PARSED_BYTES,
    )
    await runner.setup()
    try:
        await web.SockSite(runner, listening).start()
        yield
    finally:
        await runner.cleanup()


@asynccontextmanager
async def _in_background(*works: Coroutine[Any, Any, None]) -> AsyncIterator[None]:
    async with asyncio.TaskGroup() as group:
        tasks = [group.create_task(work) for work in works]
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()


@asynccontextmanager
async def _watching(
    networks: NetworkWatch, live: LiveConnections
) -> AsyncIterator[None]:
    async with _in_background(networks.run(), live.run()):
        # An empty list would look as if nothing was connected.
        await networks.wait_for_first_look()
        yield


@asynccontextmanager
async def open_server(
    platform: Platform,
    local: LocalSystem,
    port: int,
    *,
    check_url: str = DEFAULT_CHECK_URL,
    limits: Limits | None = None,
    dashboard: Traversable | None = None,
) -> AsyncIterator[Server]:
    """First the things that can fail, so that a second start disturbs nothing.

    At the end the downloads are paused and saved while the pages still see it. Then
    the pages are closed, and no request is answered any more.
    """
    platform.binder.check_support()
    files = await asyncio.to_thread(load_static, dashboard or built_folder())
    async with hold(local.locks, SERVER_LOCK) as only_one:
        if not only_one:
            raise ServerError(
                "Splice is already running. `splice login` prints a link to it."
            )
        with _listen(port) as listening:
            # Port 0 means any free one.
            port = listening.getsockname()[1]
            async with open_store(local) as store:
                networks = NetworkWatch(platform, store, check_url)
                live = LiveConnections(store.logins)
                async with (
                    _watching(networks, live),
                    open_manager(platform, local, store, limits=limits) as manager,
                ):
                    updates = LiveUpdates(manager, networks, live)
                    access = Access(port, store.logins)
                    app = _build_app(
                        access,
                        Routes(platform, store, manager, networks, updates.announce),
                        Pages(access, live, files),
                        updates,
                    )
                    async with (
                        _in_background(updates.run()),
                        _answering(app, listening),
                    ):
                        # For `splice login`.
                        await store.settings.set(PORT_SETTING, str(port))
                        try:
                            yield Server(port, store, manager, live, updates)
                        finally:
                            await manager.stop()
                            await updates.finish()


async def running_port(local: LocalSystem) -> int:
    """Where the server of another terminal listens."""
    async with hold(local.locks, SERVER_LOCK) as free:
        if free:
            raise ServerError("Splice is not running. Start it with `splice serve`.")
    async with open_store(local) as store:
        port = await store.settings.get(PORT_SETTING)
    if port is None:
        raise ServerError("Splice is still starting. Try again in a moment.")
    return int(port)


async def new_link(local: LocalSystem) -> str:
    """A link to the server that is running in another terminal."""
    port = await running_port(local)
    async with open_store(local) as store:
        return await login_link(store, port)


async def log_out_all(local: LocalSystem) -> None:
    """Works with and without a running server, which notices it within a second."""
    async with open_store(local) as store:
        await store.logins.log_out_all()
