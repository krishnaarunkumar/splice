"""Many small downloads with random trouble.

Python has no race detector. So this test records every write to disk and proves
that each piece was accepted exactly once. It prints its seed; to repeat the same
choices, run: SPLICE_STRESS_SEED=<seed> uv run pytest tests/test_stress.py
The timing of the operating system can still differ.
"""

import asyncio
import os
import random
from collections import Counter, defaultdict
from pathlib import Path

import pytest
from aiohttp import web
from engine_fakes import KB, FileServer, check_saved, downloading, is_check, saved_state
from fakes import FakeNetworks
from link_fakes import networks

from downloader.engine.models import Limits
from downloader.engine.pieces import choose_piece_size, split_file
from downloader.engine.states import DownloadState
from downloader.engine.storage import PartFile, write_at
from downloader.probe.models import CheckLimits

# Batches can run side by side: pytest tests/test_stress.py -k 'batch0'
BATCHES = 4
DOWNLOADS = 50
# More would overload the event loop in debug mode, and then healthy connections
# look stalled.
AT_ONCE = 5
CONNECTIONS = 2
NETWORKS = 3
LIMITS = Limits(
    stall_seconds=0.5,
    first_wait=0.005,
    longest_wait=0.03,
    network_failures=4,
    recheck_seconds=0.02,
    # Random errors may hit one piece often. The limit has its own tests.
    piece_failures=1000,
    no_network_seconds=30,
    poll_seconds=0.02,
    check_seconds=5,
    link_check=CheckLimits(total_seconds=5, first_wait=0.005, grace_seconds=0.2),
    duplicate_after=0,
)


class Troublemaker:
    """All random choices of one download."""

    def __init__(self, seed: str) -> None:
        self.random = random.Random(seed)
        self.server = FileServer(
            self.random.randbytes(self.random.randint(1, 80 * KB)), self.trick
        )

    async def trick(
        self, request: web.Request, number: int
    ) -> web.StreamResponse | None:
        if is_check(request):
            return None
        await asyncio.sleep(self.random.choice([0, 0, 0.002, 0.01, 0.04]))
        match self.random.randrange(25):
            case 0:
                return web.Response(status=500)
            case 1:
                return web.Response(status=429, headers={"Retry-After": "0"})
            case 2:
                return web.Response(status=503)
            case 3:
                return web.Response(status=403)
            case 4:
                # The whole file, although a part was requested.
                return web.Response(
                    body=self.server.data, headers=self.server.headers()
                )
            case 5 | 6:
                return await self.server.send(request, number, stop_after=0)
            case 7:
                await asyncio.sleep(LIMITS.stall_seconds * 1.5)
        return None

    async def change_networks(self, source: FakeNetworks) -> None:
        """Removing a network cancels all its workers in the middle of their work."""
        everything = source.interfaces[:]
        while True:
            await asyncio.sleep(self.random.uniform(0.02, 0.3))
            count = self.random.randint(0, len(everything))
            source.interfaces[:] = self.random.sample(everything, count)


async def check_cancelled(folder: Path, data: bytes) -> None:
    saved = await saved_state(folder)
    if saved.record.state is DownloadState.COMPLETED:
        # Cancelled during the very last step, which is always finished.
        assert os.listdir(folder) == ["file.bin"]
        assert (folder / "file.bin").read_bytes() == data
        return
    assert saved.record.state in (DownloadState.QUEUED, DownloadState.PAUSED)
    assert os.listdir(folder) == (["file.bin.part"] if saved.record.part else [])
    if saved.pieces:
        saved.check_pieces(data)


@pytest.mark.parametrize("batch", range(BATCHES), ids=lambda batch: f"batch{batch}")
async def test_every_piece_is_accepted_exactly_once(
    batch: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed = os.environ.get("SPLICE_STRESS_SEED") or str(random.randrange(10**9))
    # Without capture, because the seed is needed most when the test hangs.
    os.write(2, f"\nstress seed: {seed}\n".encode())
    # Small pieces, so that small files have many.
    monkeypatch.setattr("downloader.engine.pieces.SMALLEST_PIECE", 4 * KB)
    writes: defaultdict[Path, list[tuple[int, int]]] = defaultdict(list)

    def record(part: PartFile, data: bytearray, offset: int) -> None:
        writes[part.path.parent].append((offset, len(data)))
        write_at(part, data, offset)

    monkeypatch.setattr("downloader.engine.network.write_at", record)
    outcomes: Counter[str] = Counter()
    slots = asyncio.Semaphore(AT_ONCE)

    async def one(index: int) -> None:
        trouble = Troublemaker(f"{seed}-{batch}-{index}")
        folder = tmp_path / str(index)
        folder.mkdir()
        size = len(trouble.server.data)
        platform = networks(NETWORKS)
        assert isinstance(platform.network_source, FakeNetworks)
        async with (
            slots,
            downloading(
                trouble.server,
                folder,
                platform,
                limits=LIMITS,
                connections=CONNECTIONS,
            ) as (download, _),
        ):
            running = asyncio.create_task(download.run())
            changing = asyncio.create_task(
                trouble.change_networks(platform.network_source)
            )
            if trouble.random.random() < 0.2:
                delay = trouble.random.uniform(0, 0.3)
                asyncio.get_running_loop().call_later(delay, running.cancel)
            try:
                async with asyncio.timeout(40):
                    await asyncio.wait({running})
            finally:
                running.cancel()
                changing.cancel()
                await asyncio.wait({running, changing})

        starts = [offset for offset, _ in writes[folder]]
        assert len(starts) == len(set(starts)), f"download {index}: written twice"
        if running.cancelled():
            outcomes["cancelled"] += 1
            await check_cancelled(folder, trouble.server.data)
            return
        check_saved(running.result(), trouble.server)
        saved = await saved_state(folder)
        # A network may be gone before the link check, so the size is not always the
        # one for all of them.
        assert saved.record.part is not None
        piece_size = saved.record.part.piece_size
        assert piece_size in {
            choose_piece_size(size, CONNECTIONS * count)
            for count in range(1, NETWORKS + 1)
        }
        assert piece_size is not None
        expected = [(item.start, item.size) for item in split_file(size, piece_size)]
        assert sorted(writes[folder]) == expected
        assert sum(item.pieces for item in download.progress().networks) == len(
            expected
        )
        assert saved.record.state is DownloadState.COMPLETED
        assert saved.pieces == set(range(len(expected)))
        assert saved.total("saved_bytes") == size
        # Also after failures, duplicates and lost networks: every byte, once.
        assert saved.total("bytes_used") == sum(
            item.bytes_used for item in download.progress().networks
        )
        outcomes["finished"] += 1

    async with asyncio.TaskGroup() as group:
        for index in range(DOWNLOADS):
            group.create_task(one(index))
    assert outcomes["finished"] + outcomes["cancelled"] == DOWNLOADS
    assert outcomes["finished"] > DOWNLOADS / 2
    assert outcomes["cancelled"] > 0
