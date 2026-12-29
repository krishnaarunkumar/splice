"""Check one link on every network at the same time."""

import asyncio

from downloader.netif.models import NetworkInterface
from downloader.netif.session import open_session
from downloader.netif.source import Platform, SystemCommandError
from downloader.probe.headers import is_web_address
from downloader.probe.models import LinkReport, NetworkCheck, Outcome, Reply
from downloader.probe.request import Trace, failure, request_link
from downloader.probe.verdict import invalid_url, judge

# For one network, including DNS and every redirect.
NETWORK_TIMEOUT_SECONDS = 15.0


async def _check_network(
    platform: Platform, interface: NetworkInterface, url: str, seconds: float
) -> NetworkCheck:
    """Never raises for a network problem, so one network cannot cancel others."""
    trace = Trace(url)
    reply: Reply
    try:
        async with asyncio.timeout(seconds):
            servers = await platform.dns_source.servers_for(interface)
            async with open_session(
                interface.name, servers, platform.binder
            ) as session:
                reply = await request_link(session, trace)
    except TimeoutError:
        reply = failure(trace, Outcome.TIMED_OUT, "No answer in time")
    except (SystemCommandError, OSError) as error:
        reply = failure(
            trace,
            Outcome.CONNECTION_FAILED,
            f"The network could not be used ({type(error).__name__})",
        )
    return NetworkCheck(interface.name, interface.type, reply)


async def check_link(
    platform: Platform, url: str, *, seconds: float = NETWORK_TIMEOUT_SECONDS
) -> LinkReport:
    url = url.strip()
    if not is_web_address(url):
        return invalid_url()
    platform.binder.check_support()
    interfaces = await platform.network_source.list_interfaces()
    async with asyncio.TaskGroup() as group:
        tasks = [
            group.create_task(_check_network(platform, interface, url, seconds))
            for interface in interfaces
        ]
    return judge(url, [task.result() for task in tasks])
