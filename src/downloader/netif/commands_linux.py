"""Run the system's network tools without blocking the event loop."""

import asyncio
import json
import os
from asyncio.subprocess import PIPE

from downloader.netif.source import SystemCommandError

COMMAND_TIMEOUT_SECONDS = 2.0


def _environment() -> dict[str, str]:
    environment = {**os.environ, "LC_ALL": "C"}
    # The PyInstaller binary points this at its own libraries, which can break
    # system tools. It saves the original value under the _ORIG name.
    environment.pop("LD_LIBRARY_PATH", None)
    original = environment.pop("LD_LIBRARY_PATH_ORIG", None)
    if original is not None:
        environment["LD_LIBRARY_PATH"] = original
    return environment


async def run_command(*command: str) -> str:
    try:
        process = await asyncio.create_subprocess_exec(
            *command, stdout=PIPE, stderr=PIPE, env=_environment()
        )
    except OSError as error:
        raise SystemCommandError(f"cannot run {command[0]}: {error}") from error
    try:
        async with asyncio.timeout(COMMAND_TIMEOUT_SECONDS):
            output, errors = await process.communicate()
    except TimeoutError as error:
        raise SystemCommandError(f"{command[0]} did not answer in time") from error
    finally:
        # Also reached on cancellation, so that no process is left behind.
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode != 0:
        message = errors.decode(errors="replace").strip()
        raise SystemCommandError(f"{command[0]} failed: {message}")
    return output.decode(errors="replace")


async def run_json_command(*command: str) -> list[dict[str, object]]:
    """Run a command that prints a JSON list of objects."""
    output = await run_command(*command)
    try:
        # `ip -j` prints nothing at all, not [], for some empty results.
        data = json.loads(output or "[]")
    except json.JSONDecodeError as error:
        raise SystemCommandError(f"{command[0]} gave invalid JSON") from error
    if not isinstance(data, list):
        raise SystemCommandError(f"{command[0]} gave unexpected JSON")
    return [item for item in data if isinstance(item, dict)]
