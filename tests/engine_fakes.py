"""A file server that can misbehave, and helpers to download from it."""

import asyncio
import hashlib
import os
import random
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

from aiohttp import web
from link_fakes import networks, serve

from downloader.engine.downloader import Download, DownloadResult
from downloader.engine.local import Disk
from downloader.engine.local_linux import LinuxDisk, linux_system
from downloader.engine.models import Checksum, DownloadRequest, Limits
from downloader.engine.resume import ResumeOptions
from downloader.engine.states import DownloadState
from downloader.netif.source import Platform
from downloader.probe.models import CheckLimits
from downloader.store.database import open_database
from downloader.store.downloads import DownloadStore
from downloader.store.models import DownloadRecord, Usage

KB = 1024
QUICK = Limits(
    stall_seconds=0.5,
    first_wait=0.01,
    longest_wait=0.05,
    recheck_seconds=0.05,
    no_network_seconds=0.4,
    poll_seconds=0.02,
    check_seconds=2,
    link_check=CheckLimits(total_seconds=2, first_wait=0.01, grace_seconds=0.5),
    duplicate_after=0.05,
    usage_seconds=0.05,
)

# Gets the request and the number of the network. May answer in its own way.
Trick = Callable[[web.Request, int], Awaitable[web.StreamResponse | None]]


async def _no_trick(_: web.Request, __: int) -> None:
    return None


@dataclass
class FileServer:
    data: bytes
    trick: Trick = _no_trick
    etag: str | None = '"v1"'
    last_modified: str | None = None
    # Seconds before each 16 KB, by network number.
    pause: dict[int, float] = field(default_factory=dict)
    requests: list[tuple[int, str, str]] = field(default_factory=list)

    async def handle(self, request: web.Request) -> web.StreamResponse:
        network = int((request.remote or "").rpartition(".")[2]) - 2
        wanted = request.headers.get("Range", "")
        self.requests.append((network, request.path, wanted))
        answer = await self.trick(request, network)
        return answer or await self.send(request, network)

    def headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/octet-stream"}
        if self.etag:
            headers["ETag"] = self.etag
        if self.last_modified:
            headers["Last-Modified"] = self.last_modified
        return headers

    async def send(
        self, request: web.Request, network: int, stop_after: int | None = None
    ) -> web.StreamResponse:
        """A correct range reply. With stop_after, the connection then breaks."""
        match = re.fullmatch(r"bytes=(\d+)-(\d+)", request.headers["Range"])
        assert match is not None
        start, last = int(match[1]), int(match[2])
        body = self.data[start : last + 1]
        headers = self.headers()
        headers["Content-Range"] = f"bytes {start}-{last}/{len(self.data)}"
        headers["Content-Length"] = str(len(body))
        response = web.StreamResponse(status=206, headers=headers)
        await response.prepare(request)
        for offset in range(0, len(body), 16 * KB):
            if len(body) > 1 and (pause := self.pause.get(network)):
                await asyncio.sleep(pause)
            if stop_after is not None and offset >= stop_after:
                assert request.transport is not None
                request.transport.abort()
                break
            await response.write(body[offset : offset + 16 * KB])
        return response


def is_check(request: web.Request) -> bool:
    return request.headers.get("Range") == "bytes=0-0"


def random_file(size: int = 3000 * KB, seed: int | None = None) -> bytes:
    return os.urandom(size) if seed is None else random.Random(seed).randbytes(size)


@asynccontextmanager
async def downloading(
    server: FileServer,
    folder: Path,
    platform: Platform | None = None,
    *,
    limits: Limits = QUICK,
    connections: int = 2,
    path: str = "/file.bin",
    checksum: Checksum | None = None,
    chosen: tuple[str, ...] | None = None,
    disk: Disk | None = None,
    url: str | None = None,
) -> AsyncIterator[tuple[Download, list[str]]]:
    told: list[str] = []
    async with (
        serve(server.handle) as base,
        open_database(_database_of(folder)) as database,
    ):
        store = DownloadStore(database)
        record = await store.add(
            DownloadRequest(url or base + path, folder, chosen, connections, checksum)
        )
        yield (
            Download(
                platform or networks(2),
                record,
                store,
                disk or LinuxDisk(),
                limits=limits,
                tell=told.append,
            ),
            told,
        )


class Bench:
    """One download that can be run several times, as after a kill or a pause."""

    def __init__(
        self, store: DownloadStore, number: int, platform: Platform, state: Path
    ) -> None:
        self.local = linux_system(state)
        self.store = store
        self.number = number
        self.platform = platform
        self.told: list[str] = []
        self.limits = QUICK

    async def again(self, options: ResumeOptions | None = None) -> Download:
        if (await self.record()).state is not DownloadState.QUEUED:
            await self.store.change_state(self.number, DownloadState.QUEUED)
        return Download(
            self.platform,
            await self.record(),
            self.store,
            LinuxDisk(),
            options=options,
            limits=self.limits,
            tell=self.told.append,
        )

    async def record(self) -> DownloadRecord:
        return await self.store.get(self.number)

    async def pause_early(self) -> None:
        """Run it, and pause as soon as some pieces are recorded."""
        download = await self.again()
        running = asyncio.create_task(download.run())
        async with asyncio.timeout(10):
            while not download.progress().done_bytes:  # noqa: ASYNC110
                await asyncio.sleep(0.005)
        download.pause()
        await asyncio.wait({running})
        assert running.cancelled()
        assert (await self.record()).state is DownloadState.PAUSED


@asynccontextmanager
async def bench(
    server: FileServer,
    folder: Path,
    platform: Platform | None = None,
    checksum: Checksum | None = None,
) -> AsyncIterator[Bench]:
    async with (
        serve(server.handle) as base,
        open_database(_database_of(folder)) as database,
    ):
        store = DownloadStore(database)
        request = DownloadRequest(f"{base}/file.bin", folder, checksum=checksum)
        record = await store.add(request)
        yield Bench(
            store, record.id, platform or networks(2), _database_of(folder).parent
        )


def _database_of(folder: Path) -> Path:
    # Beside the folder, so that tests can list what a download left in it.
    return folder.parent / f"{folder.name}-state" / "splice.db"


@dataclass(frozen=True)
class Saved:
    """What the database says about the newest download."""

    record: DownloadRecord
    pieces: set[int]
    usage: list[Usage]

    def total(self, name: str) -> int:
        return sum(getattr(item, name) for item in self.usage)

    def check_pieces(self, data: bytes) -> None:
        """Every recorded piece must really be in the part file."""
        part = self.record.part
        assert part is not None
        assert part.piece_size is not None
        found = part.path.read_bytes()
        assert len(found) == len(data) == part.version.size
        for index in self.pieces:
            place = slice(index * part.piece_size, (index + 1) * part.piece_size)
            assert found[place] == data[place]


async def saved_state(folder: Path) -> Saved:
    async with open_database(_database_of(folder)) as database:
        store = DownloadStore(database)
        record = (await store.list_all())[-1]
        return Saved(
            record,
            set(await store.completed_pieces(record.id)),
            await store.usage(record.id),
        )


def check_saved(result: DownloadResult, server: FileServer) -> None:
    """Every finished download is compared with the original."""
    saved = result.path.read_bytes()
    assert hashlib.sha256(saved).digest() == hashlib.sha256(server.data).digest()
    assert not list(result.path.parent.glob("*.part"))
