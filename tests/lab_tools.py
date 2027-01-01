"""What the tests in the lab share."""

import asyncio
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

import pytest

from downloader.engine.tasks import finish_first

NAMES = ["fast", "medium", "slow"]
LINK = "http://files.lab.test/files/test.bin"

Control = Callable[[str, str], Awaitable[None]]


@pytest.fixture
def lab() -> Path:
    if "SPLICE_LAB" not in os.environ:
        pytest.fail("not in the lab; use: make lab-test")
    return Path(os.environ["SPLICE_LAB"])


@pytest.fixture
async def control(lab: Path) -> AsyncIterator[Control]:
    """Ask the lab to change a network, and undo it after the test."""
    opposite = {
        "unplug": "plug",
        "strict": "loose",
        "cut": "repair",
        "mute-dns": "repair",
    }
    undo: list[tuple[str, str]] = []

    def send(action: str, name: str) -> None:
        (lab / "control").write_text(f"{action} {name}\n")
        assert (lab / "reply").read_text() == "ok\n"

    async def send_and_note(action: str, name: str) -> None:
        await asyncio.to_thread(send, action, name)
        if action in opposite:
            undo.append((opposite[action], name))
        else:
            undo.remove((action, name))

    async def change(action: str, name: str) -> None:
        # A cancelled test must not leave a change behind that nobody undoes.
        await finish_first(asyncio.create_task(send_and_note(action, name)))

    yield change
    for action, name in undo:
        await asyncio.to_thread(send, action, name)


def received_bytes(name: str) -> int:
    counter = Path("/sys/class/net", name, "statistics/rx_bytes")
    return int(counter.read_text())
