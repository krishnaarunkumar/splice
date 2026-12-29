"""The `splice networks` command."""

import asyncio
import sys

from downloader.netif.models import NetworkInterface, NetworkReport
from downloader.netif.reachability import check_internet
from downloader.netif.source import (
    Platform,
    SystemCommandError,
    UnsupportedKernelError,
)
from downloader.netif.table import format_table
from downloader.netif.watcher import NetworkMonitor

CLEAR_SCREEN = "\x1b[H\x1b[2J"


async def show_networks(platform: Platform, check_url: str) -> None:
    async def report(interface: NetworkInterface) -> NetworkReport:
        return NetworkReport(
            interface, await check_internet(platform, interface, check_url)
        )

    interfaces = await platform.network_source.list_interfaces()
    async with asyncio.TaskGroup() as group:
        tasks = [group.create_task(report(interface)) for interface in interfaces]
    print(format_table([task.result() for task in tasks]))


async def _print_updates(monitor: NetworkMonitor) -> None:
    while True:
        await monitor.updated.wait()
        monitor.updated.clear()
        # Clearing makes sense on a screen, but not in a file or a pipe.
        start = CLEAR_SCREEN if sys.stdout.isatty() else ""
        print(f"{start}{format_table(monitor.reports())}\n", flush=True)


async def watch_networks(platform: Platform, check_url: str) -> None:
    monitor = NetworkMonitor(platform, check_url)
    async with asyncio.TaskGroup() as group:
        group.create_task(monitor.run())
        group.create_task(_print_updates(monitor))


def run_networks(platform: Platform, check_url: str, *, watch: bool) -> int:
    action = watch_networks if watch else show_networks
    exit_code = 0
    try:
        platform.binder.check_support()
        asyncio.run(action(platform, check_url))
    except* (SystemCommandError, UnsupportedKernelError) as errors:
        for error in flatten_errors(errors):
            print(f"splice: {error}", file=sys.stderr)
        exit_code = 1
    except* KeyboardInterrupt:
        # Ctrl+C is the normal way to leave --watch.
        exit_code = 0 if watch else 130
    return exit_code


def flatten_errors(group: BaseExceptionGroup[BaseException]) -> list[BaseException]:
    """TaskGroups wrap errors in groups, and those can be nested."""
    found: list[BaseException] = []
    for error in group.exceptions:
        if isinstance(error, BaseExceptionGroup):
            found.extend(flatten_errors(error))
        else:
            found.append(error)
    return found
