"""The commands `splice serve`, `splice login` and `splice logout`."""

import asyncio
import signal
import sys

from downloader.api.browser_linux import has_screen, open_browser
from downloader.api.server import (
    Server,
    log_out_all,
    login_link,
    new_link,
    open_server,
)
from downloader.engine.command import exit_code_of, run_async
from downloader.engine.local import LocalSystem
from downloader.netif.source import Platform

DEFAULT_PORT = 8080
_STOPPED_BY_USER = {128 + signal.SIGINT, 128 + signal.SIGTERM}


async def _welcome(server: Server, *, browser: bool) -> None:
    print(
        f"Splice is running on {server.address}\n"
        "Ctrl+C stops it and pauses the downloads.",
        flush=True,
    )
    on_screen = sys.stdout.isatty()
    browser = browser and has_screen()
    if not on_screen:
        # The output may be a log, and login links do not belong there.
        print("`splice login` prints a login link.", flush=True)
    if not on_screen and not browser:
        return
    link = await login_link(server.store, server.port)
    if on_screen:
        print(f"Log in with this link. It works once, for 10 minutes:\n  {link}")
    if browser:
        await open_browser(link)


async def _serve(
    platform: Platform, local: LocalSystem, port: int, *, browser: bool
) -> None:
    async with open_server(platform, local, port) as server:
        await _welcome(server, browser=browser)
        # Until Ctrl+C or SIGTERM cancels this task.
        await asyncio.Event().wait()


def run_serve(
    platform: Platform, local: LocalSystem, port: int, *, browser: bool
) -> int:
    """Stopping it is the normal way to end, so then the exit code is 0."""
    code = exit_code_of(
        lambda: run_async(_serve(platform, local, port, browser=browser))
    )
    return 0 if code in _STOPPED_BY_USER else code


def run_login(local: LocalSystem) -> int:
    # The user asked for this link, so it is printed even into a pipe.
    return exit_code_of(lambda: print(run_async(new_link(local))))


def run_logout(local: LocalSystem) -> int:
    code = exit_code_of(lambda: run_async(log_out_all(local)))
    if code == 0:
        print(
            "Every browser is logged out. Downloads are not affected.\n"
            "While the server runs, `splice login` prints a new link."
        )
    return code
