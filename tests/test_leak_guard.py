"""Prove that the test setup catches leaks, using the real pytest settings."""

from pathlib import Path

import pytest

TESTS = Path(__file__).parent

FORGOTTEN_TASK = """
import asyncio

async def test_forgets_a_task() -> None:
    forgotten = asyncio.create_task(asyncio.sleep(60))
"""

LOST_EXCEPTION = """
import asyncio

async def fail() -> None:
    raise RuntimeError("lost")

async def test_loses_an_exception() -> None:
    asyncio.create_task(fail())
    await asyncio.sleep(0)
"""

UNCLOSED_SOCKET = """
import socket

def test_leaves_a_socket_open() -> None:
    socket.socket()
"""


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (FORGOTTEN_TASK, "*tasks still running after the test*"),
        (LOST_EXCEPTION, "*Task exception was never retrieved*"),
        (UNCLOSED_SOCKET, "*ResourceWarning*unclosed*"),
    ],
    ids=["forgotten-task", "lost-exception", "unclosed-socket"],
)
def test_leak_fails_the_run(
    pytester: pytest.Pytester, source: str, expected: str
) -> None:
    pytester.makepyprojecttoml((TESTS.parent / "pyproject.toml").read_text())
    pytester.makeconftest((TESTS / "leak_guard.py").read_text())
    pytester.makepyfile(source)

    result = pytester.runpytest_subprocess(".")

    assert result.ret != 0
    result.stdout.fnmatch_lines([expected])
