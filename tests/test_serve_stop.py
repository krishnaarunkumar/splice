"""Stop a real `splice serve` during a download, and continue after a restart."""

import asyncio
import hashlib
import signal
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path

import aiohttp
import pytest
from api_fakes import busy_port, new_session
from lab_tools import LINK
from test_kill import Program, assert_recorded_pieces_are_on_disk, requested_pieces

pytestmark = pytest.mark.lab


def free_port() -> int:
    with busy_port() as listening:
        port: int = listening.getsockname()[1]
        return port


@pytest.fixture
def ctrl_c_works() -> Iterator[None]:
    """A shell lets its background programs ignore Ctrl+C, and ours inherit that."""
    before = signal.signal(signal.SIGINT, signal.default_int_handler)
    yield
    signal.signal(signal.SIGINT, before)


@asynccontextmanager
async def serving(
    program: Program, port: int
) -> AsyncIterator[asyncio.subprocess.Process]:
    process = await program.start(
        "serve", "--no-browser", "--include-virtual", "--port", str(port)
    )
    try:
        async with asyncio.timeout(20):
            while b"is running on" not in program.output.read_bytes():
                assert process.returncode is None, program.output.read_text()
                await asyncio.sleep(0.02)
        yield process
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGINT])
async def test_stopping_a_real_server(
    lab: Path,
    tmp_path: Path,
    number: signal.Signals,
    ctrl_c_works: None,
) -> None:
    original = (lab / "files" / "test.bin").read_bytes()
    digest = hashlib.sha256(original).hexdigest()
    folder = tmp_path / "files"
    folder.mkdir()
    program, port = Program(tmp_path), free_port()
    # The second program must not overwrite the output of the server.
    login = Program(tmp_path)
    login.output = tmp_path / "login.txt"
    address = f"http://127.0.0.1:{port}"
    async with new_session(None) as session:
        session.headers["Origin"] = address
        async with serving(program, port) as process:
            link = (await login.finish("login")).strip()
            async with session.get(link) as reply:
                assert reply.status == 200
            body = {"url": LINK, "folder": str(folder), "connections": 1,
                    "checksum": digest}  # fmt: skip
            async with session.post(f"{address}/api/downloads", json=body) as reply:
                assert reply.status == 201
            async with session.ws_connect(f"{address}/api/live") as page:
                async with asyncio.timeout(20):
                    while not (saved := program.saved()) or len(saved.pieces) < 2:
                        await page.receive_json()
                started = time.monotonic()
                process.send_signal(number)
                states = []
                async with asyncio.timeout(10):
                    while (message := await page.receive()).type is (
                        aiohttp.WSMsgType.TEXT
                    ):
                        states += [
                            item.get("state")
                            for item in message.json().get("downloads", [])
                        ]
                    # The page saw the pause, and then a normal goodbye.
                    assert "paused" in states
                    assert message.data == aiohttp.WSCloseCode.GOING_AWAY
                    assert await process.wait() == 0
                assert time.monotonic() - started < 5
        text = program.output.read_text()
        assert "Traceback" not in text
        assert "token=" not in text
        saved = program.saved_after_kill()
        assert saved is not None
        assert saved.state == "paused"
        assert len(saved.pieces) >= 2
        assert_recorded_pieces_are_on_disk(saved, original)

        # The same cookie works after the restart, and nothing is fetched twice.
        async with serving(program, port):
            again = time.monotonic()
            one = f"{address}/api/downloads/1"
            async with session.post(f"{one}/resume") as reply:
                assert reply.status == 200
            async with asyncio.timeout(60):
                while True:
                    async with session.get(one) as reply:
                        found = await reply.json()
                    if found["state"] == "completed":
                        break
                    assert found["error"] is None
                    await asyncio.sleep(0.1)
    assert hashlib.sha256((folder / "test.bin").read_bytes()).hexdigest() == digest
    assert saved.piece_size is not None
    asked = requested_pieces(lab, again, time.monotonic(), saved.piece_size)
    assert asked
    assert not saved.pieces & set(asked)
