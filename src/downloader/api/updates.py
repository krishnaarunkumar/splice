"""Live updates: every page gets a snapshot first, and then only what changed.

One task looks at the state and puts the same text into the queue of each page. It
never waits for a page, so a slow browser delays neither the others nor a download.
"""

import asyncio
import json
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from typing import Any

from aiohttp import WSCloseCode, web

from downloader.api.access import COOKIE
from downloader.api.live import LiveConnections
from downloader.api.networks import NetworkWatch
from downloader.api.output import (
    Json,
    changed_runs,
    download_fields,
    map_fields,
    network_fields,
    piece_runs,
)
from downloader.engine.manager import DownloadManager, DownloadView
from downloader.engine.models import DownloadError
from downloader.engine.pieces import ShownPiece
from downloader.engine.states import FINISHED_STATES, RUNNING_STATES
from downloader.store.migrations import StoreError

_LOOK_SECONDS = 0.25
# The database is asked less often: for downloads of a terminal, and for the networks.
_TERMINAL_SECONDS = 2.0
_NETWORK_SECONDS = 1.0
# About two seconds of changes.
_LONGEST_QUEUE = 8
# A browser that takes nothing for this long is disconnected.
_SECONDS_TO_TAKE = 10.0
# How long the pages may take to say goodbye when the server stops.
_SECONDS_TO_CLOSE = 2.0
# A page has nothing to say here.
_LONGEST_INPUT = 1024


@dataclass(eq=False, slots=True)
class _Page:
    """One open page. None in its queue closes the connection."""

    queue: asyncio.Queue[str | None] = field(
        default_factory=lambda: asyncio.Queue(_LONGEST_QUEUE)
    )
    needs_snapshot: bool = True

    def put(self, text: str) -> None:
        try:
            self.queue.put_nowait(text)
        except asyncio.QueueFull:
            # Old changes are useless without the lost ones. Begin again.
            self._empty()
            self.needs_snapshot = True

    def end(self) -> None:
        if self.queue.full():
            self._empty()
        self.queue.put_nowait(None)

    def _empty(self) -> None:
        while not self.queue.empty():
            self.queue.get_nowait()


@dataclass(frozen=True, slots=True)
class _Shown:
    """One download at one moment."""

    view: DownloadView
    fields: Json
    pieces: list[ShownPiece]


@dataclass(frozen=True, slots=True)
class _State:
    """Everything that the pages show at one moment."""

    networks: list[Json] = field(default_factory=list)
    downloads: dict[int, _Shown] = field(default_factory=dict)


def _download_changes(old: _Shown | None, new: _Shown) -> Json:
    """Only the fields that changed. Empty if nothing did."""
    if old is None:
        return {**new.fields, "pieces": piece_runs(new.pieces)}
    changes = {
        name: value for name, value in new.fields.items() if value != old.fields[name]
    }
    if runs := changed_runs(old.pieces, new.pieces):
        changes["pieces"] = runs
    return changes and {"id": new.view.record.id, **changes}


def _changes(old: _State, new: _State, ended: dict[int, _Shown]) -> Json:
    changes: Json = {}
    if new.networks != old.networks:
        changes["networks"] = new.networks
    downloads = [
        found
        for number, shown in (new.downloads | ended).items()
        if (found := _download_changes(old.downloads.get(number), shown))
    ]
    if downloads:
        changes["downloads"] = downloads
    if gone := (old.downloads.keys() | ended.keys()) - new.downloads.keys():
        changes["gone"] = sorted(gone)
    return changes


def _message(kind: str, number: int, content: Json) -> str:
    # Short separators, because there are many of these.
    return json.dumps({"type": kind, "seq": number, **content}, separators=(",", ":"))


def _snapshot(state: _State) -> dict[str, Any]:
    return {
        "networks": state.networks,
        "downloads": [
            _download_changes(None, shown) for shown in state.downloads.values()
        ],
    }


async def _send(page: _Page, request: web.Request, to: web.WebSocketResponse) -> None:
    # A page that left is no error. The handler notices it too.
    with suppress(ConnectionError):
        while (text := await page.queue.get()) is not None:
            try:
                async with asyncio.timeout(_SECONDS_TO_TAKE):
                    await to.send_str(text)
            except TimeoutError:
                # Closing politely would wait for the same browser again.
                if request.transport is not None:
                    request.transport.abort()
                return
        await to.close(code=WSCloseCode.GOING_AWAY, message=b"Splice stopped")


class LiveUpdates:
    """Looks only while a page is open."""

    def __init__(
        self, manager: DownloadManager, networks: NetworkWatch, live: LiveConnections
    ) -> None:
        self._manager = manager
        self._networks = networks
        self._live = live
        self._pages: set[_Page] = set()
        self._nobody = asyncio.Event()
        self._nobody.set()
        self._look_now = asyncio.Event()
        self._state = _State()
        # Counts the changes, so that a page can see that it missed none.
        self._number = 0
        self._networks_read = self._all_read = float("-inf")
        self._stopping = self._ended = False
        # Downloads that stopped running, until the pages know about it.
        self._runs_over: set[int] = set()

    async def handle(self, request: web.Request) -> web.WebSocketResponse:
        """GET /api/live. Host, Origin and cookie have been checked by now."""
        connection = web.WebSocketResponse(
            # Nothing leaves this computer, so compressing would only cost time.
            compress=False,
            max_msg_size=_LONGEST_INPUT,
        )
        await connection.prepare(request)
        cookie = request.cookies.get(COOKIE, "")
        with self._live.joined(connection, cookie), self._joined() as page:
            async with asyncio.TaskGroup() as group:
                sending = group.create_task(_send(page, request, connection))
                # Reading is needed to notice that the page was closed.
                async for _ in connection:
                    pass
                sending.cancel()
        return connection

    @contextmanager
    def _joined(self) -> Iterator[_Page]:
        page = _Page()
        self._pages.add(page)
        self._nobody.clear()
        self._look_now.set()
        if self._ended:
            page.end()
        try:
            yield page
        finally:
            self._pages.discard(page)
            if not self._pages:
                self._nobody.set()

    def announce(self, kind: str, content: Json) -> None:
        """Something that happens once, so it is in no snapshot and has no number."""
        text = json.dumps({"type": kind, **content}, separators=(",", ":"))
        for page in self._pages:
            if not page.needs_snapshot:
                page.put(text)

    async def run(self) -> None:
        while not self._ended:
            self._look_now.clear()
            last = self._stopping
            if self._pages:
                # If the database is busy, look again. This must not end the server.
                with suppress(StoreError):
                    await self._look()
            if last:
                self._ended = True
                for page in self._pages:
                    page.end()
                return
            with suppress(TimeoutError):
                async with asyncio.timeout(_LOOK_SECONDS if self._pages else None):
                    await self._look_now.wait()

    async def finish(self) -> None:
        """Show the last state, then close every page."""
        self._stopping = True
        self._look_now.set()
        with suppress(TimeoutError):
            async with asyncio.timeout(_SECONDS_TO_CLOSE):
                await self._nobody.wait()

    async def _look(self) -> None:
        self._runs_over |= self._manager.take_ended()
        old, new = self._state, await self._read()
        changes = _changes(old, new, await self._just_ended(old, new))
        # From here on nothing waits, so no page can join between two messages.
        self._state = new
        self._runs_over.clear()
        if changes:
            self._number += 1
            text = _message("changes", self._number, changes)
            for page in self._pages:
                if not page.needs_snapshot:
                    page.put(text)
        newcomers = [page for page in self._pages if page.needs_snapshot]
        if newcomers:
            text = _message("snapshot", self._number, _snapshot(new))
            for page in newcomers:
                page.needs_snapshot = False
                page.put(text)

    async def _read(self) -> _State:
        now = time.monotonic()
        known = self._state.downloads
        reuse = {number: shown.view for number, shown in known.items()}
        if now - self._all_read >= _TERMINAL_SECONDS:
            self._all_read, reuse = now, {}
        networks = self._state.networks
        if now - self._networks_read >= _NETWORK_SECONDS:
            networks = [network_fields(view) for view in await self._networks.views()]
            self._networks_read = now
        downloads = {}
        for view in await self._manager.active(reuse):
            number = view.record.id
            # One that was removed in this moment has gone at the next look.
            with suppress(DownloadError):
                downloads[number] = await self._show(view, known.get(number))
        return _State(networks, downloads)

    async def _show(self, view: DownloadView, old: _Shown | None) -> _Shown:
        runs_here = view.record.state in RUNNING_STATES and not view.in_terminal
        if old is not None and old.view == view and not runs_here:
            # Its pieces are in the database, and they are the same too.
            return old
        found = await self._manager.piece_map(view.record.id)
        fields = {**download_fields(view), **map_fields(found)}
        return _Shown(view, fields, found.pieces)

    async def _just_ended(self, old: _State, new: _State) -> dict[int, _Shown]:
        """The last state of those that went into the history since the last look."""
        ended = {}
        for number in (old.downloads.keys() | self._runs_over) - new.downloads.keys():
            # Removed ones are in no list any more.
            with suppress(DownloadError):
                view = await self._manager.view(number)
                if view.record.state in FINISHED_STATES:
                    ended[number] = await self._show(view, None)
        return ended
