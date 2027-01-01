"""The REST endpoints. They check the input, call the engine and show the result."""

import asyncio
from collections.abc import Callable
from dataclasses import replace
from http import HTTPStatus

from aiohttp import web

from downloader.api.errors import invalid
from downloader.api.input import LARGEST_NUMBER, Fields, query_number, read_fields
from downloader.api.networks import NetworkWatch
from downloader.api.output import (
    Json,
    check_fields,
    download_fields,
    link_fields,
    map_fields,
    network_fields,
    piece_runs,
    settings_fields,
)
from downloader.engine.manager import DownloadManager, DownloadView
from downloader.engine.models import DownloadRequest
from downloader.engine.resume import ResumeOptions
from downloader.netif.source import Platform
from downloader.probe.checker import check_link
from downloader.probe.models import NetworkCheck
from downloader.store.downloads import DownloadStore
from downloader.store.settings import MOST_RUNNING

_MOST_HISTORY = 200
_HISTORY = 50
_LONGEST_WATCH = 64


def _id(request: web.Request) -> int:
    # The route accepts only digits here, and not more than SQLite can hold.
    return int(request.match_info["id"])


def _reply(view: DownloadView, status: int = HTTPStatus.OK) -> web.Response:
    return web.json_response(download_fields(view), status=status)


def _resume_options(fields: Fields) -> ResumeOptions:
    options = ResumeOptions(
        same_file=fields.flag("same_file"),
        restart=fields.flag("restart"),
        delete_replaced=fields.flag("delete_replaced"),
    )
    if options.same_file and options.restart:
        raise invalid("same_file and restart: use only one of them.")
    if options.delete_replaced and not options.restart:
        raise invalid("delete_replaced: this needs restart.")
    return options


class Routes:
    def __init__(
        self,
        platform: Platform,
        store: DownloadStore,
        manager: DownloadManager,
        networks: NetworkWatch,
        # Tells every open page at once: the kind of the message, and its content.
        announce: Callable[[str, Json], None],
    ) -> None:
        self._platform = platform
        self._store = store
        self._manager = manager
        self._networks = networks
        self._announce = announce
        # Two changes at once must not undo each other.
        self._settings_lock = asyncio.Lock()

    def table(self) -> list[web.RouteDef]:
        # At most 15 digits: these fit in SQLite, and JavaScript counts them right.
        one = "/api/downloads/{id:[0-9]{1,15}}"
        return [
            web.get("/api/networks", self.list_networks),
            web.put("/api/networks/{id:[0-9]{1,15}}/limit", self.set_limit),
            web.post("/api/link-check", self.check_link),
            web.get("/api/downloads", self.list_downloads),
            web.post("/api/downloads", self.create),
            web.get(one, self.show),
            web.delete(one, self.remove),
            web.post(f"{one}/pause", self.pause),
            web.post(f"{one}/resume", self.resume),
            web.post(f"{one}/retry", self.retry),
            web.post(f"{one}/cancel", self.cancel),
            web.put(f"{one}/link", self.replace_link),
            web.get("/api/history", self.show_history),
            web.delete("/api/history", self.clear_history),
            web.get("/api/settings", self.show_settings),
            web.patch("/api/settings", self.change_settings),
        ]

    # --- networks and links -------------------------------------------------------

    async def list_networks(self, _: web.Request) -> web.Response:
        views = await self._networks.views()
        return web.json_response({"networks": [network_fields(view) for view in views]})

    async def set_limit(self, request: web.Request) -> web.Response:
        fields = await read_fields(request, "daily_bytes")
        if "daily_bytes" not in fields:
            raise invalid("daily_bytes: give a number of bytes, or null for no limit.")
        limit = (
            None
            if fields.is_null("daily_bytes")
            else fields.number("daily_bytes", LARGEST_NUMBER)
        )
        number = _id(request)
        await self._store.networks.set_daily_limit(number, limit)
        views = await self._networks.views()
        # It exists: otherwise the line before would have raised an error.
        changed = next(view for view in views if view.record.id == number)
        return web.json_response(network_fields(changed))

    async def check_link(self, request: web.Request) -> web.Response:
        fields = await read_fields(request, "url", "watch")
        # The page chose it, so that it knows its own check among those of others.
        watch = fields.text("watch", _LONGEST_WATCH) if "watch" in fields else None

        def tell(check: NetworkCheck) -> None:
            if watch is not None:
                content = {"watch": watch, "network": check_fields(check)}
                self._announce("link_answer", content)

        report = await check_link(self._platform, fields.any_url(), on_answer=tell)
        return web.json_response(link_fields(report))

    # --- downloads ----------------------------------------------------------------

    async def list_downloads(self, _: web.Request) -> web.Response:
        views = await self._manager.active()
        return web.json_response(
            {"downloads": [download_fields(view) for view in views]}
        )

    async def show(self, request: web.Request) -> web.Response:
        number = _id(request)
        view = await self._manager.view(number)
        found = await self._manager.piece_map(number)
        return web.json_response(
            {
                **download_fields(view),
                **map_fields(found),
                "pieces": piece_runs(found.pieces),
            }
        )

    async def create(self, request: web.Request) -> web.Response:
        fields = await read_fields(
            request, "url", "folder", "networks", "connections", "checksum"
        )
        settings = await self._store.settings.load()
        view = await self._manager.create(
            DownloadRequest(
                fields.url(),
                await fields.folder() if "folder" in fields else settings.folder,
                fields.networks(),
                (
                    fields.connections()
                    if "connections" in fields
                    else settings.connections
                ),
                fields.checksum(),
            )
        )
        return _reply(view, HTTPStatus.CREATED)

    async def pause(self, request: web.Request) -> web.Response:
        await read_fields(request)
        return _reply(await self._manager.pause(_id(request)))

    async def resume(self, request: web.Request) -> web.Response:
        options, networks = await self._how_to_continue(request)
        return _reply(
            await self._manager.resume(_id(request), options, networks=networks)
        )

    async def retry(self, request: web.Request) -> web.Response:
        options, networks = await self._how_to_continue(request)
        return _reply(
            await self._manager.retry(_id(request), options, networks=networks)
        )

    async def _how_to_continue(
        self, request: web.Request
    ) -> tuple[ResumeOptions, tuple[str, ...] | None]:
        fields = await read_fields(
            request, "networks", "same_file", "restart", "delete_replaced"
        )
        networks = None
        if "networks" in fields:
            # For the engine, an empty choice means every network from now on.
            networks = fields.networks() or ()
        return _resume_options(fields), networks

    async def cancel(self, request: web.Request) -> web.Response:
        fields = await read_fields(request, "delete_replaced")
        view, kept = await self._manager.cancel(
            _id(request), delete_replaced=fields.flag("delete_replaced")
        )
        return web.json_response(
            {
                "download": download_fields(view),
                "kept_file": None if kept is None else str(kept),
            }
        )

    async def replace_link(self, request: web.Request) -> web.Response:
        url = (await read_fields(request, "url")).url()
        return _reply(await self._manager.replace_link(_id(request), url))

    async def remove(self, request: web.Request) -> web.Response:
        await self._manager.remove(_id(request))
        return web.Response(status=HTTPStatus.NO_CONTENT)

    # --- history and settings -----------------------------------------------------

    async def show_history(self, request: web.Request) -> web.Response:
        views = await self._manager.history(
            before=query_number(request, "before", LARGEST_NUMBER),
            limit=query_number(request, "limit", _MOST_HISTORY) or _HISTORY,
        )
        return web.json_response(
            {"downloads": [download_fields(view) for view in views]}
        )

    async def clear_history(self, _: web.Request) -> web.Response:
        return web.json_response({"removed": await self._manager.remove_finished()})

    async def show_settings(self, _: web.Request) -> web.Response:
        return web.json_response(settings_fields(await self._store.settings.load()))

    async def change_settings(self, request: web.Request) -> web.Response:
        fields = await read_fields(request, "folder", "connections", "max_running")
        async with self._settings_lock:
            settings = await self._store.settings.load()
            if "folder" in fields:
                settings = replace(settings, folder=await fields.folder())
            if "connections" in fields:
                settings = replace(settings, connections=fields.connections())
            if "max_running" in fields:
                most = fields.number("max_running", MOST_RUNNING)
                settings = replace(settings, max_running=most)
            await self._manager.change_settings(settings)
        return web.json_response(settings_fields(settings))
