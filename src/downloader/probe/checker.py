"""Check one link on every network at the same time."""

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import replace

from downloader.netif.models import NetworkInterface
from downloader.netif.session import open_session
from downloader.netif.source import Platform, SystemCommandError
from downloader.netif.stage import Stage
from downloader.probe.cause import find_cause
from downloader.probe.headers import is_web_address
from downloader.probe.models import (
    CheckLimits,
    LinkReport,
    NetworkCheck,
    Outcome,
    Reply,
    Retry,
)
from downloader.probe.request import Trace, failure, out_of_time, request_link
from downloader.probe.verdict import USABLE, invalid_url, judge

OnRetry = Callable[[Retry], None]
OnAnswer = Callable[[NetworkCheck], None]

# Only these are worth another try. A real answer, even a bad one, stays the same.
_NO_ANSWER = {
    Outcome.TIMED_OUT,
    Outcome.NOT_CONNECTED,
    Outcome.DNS_FAILED,
    Outcome.NAME_NOT_FOUND,
    Outcome.CONNECTION_FAILED,
}


def _ignore(_: Retry | NetworkCheck) -> None:
    pass


async def _ask_once(
    platform: Platform, interface: NetworkInterface, trace: Trace, limits: CheckLimits
) -> Reply:
    try:
        servers = await platform.dns_source.servers_for(interface)
        # A new session each time, so that nothing of a broken one is used again.
        async with open_session(
            interface.name,
            servers,
            platform.binder,
            connect_seconds=limits.connect_seconds,
        ) as session:
            return await request_link(session, trace)
    except (SystemCommandError, OSError) as error:
        return failure(
            trace,
            Outcome.CONNECTION_FAILED,
            f"The network could not be used ({type(error).__name__})",
        )


async def check_network(
    platform: Platform,
    interface: NetworkInterface,
    url: str,
    limits: CheckLimits,
    on_retry: OnRetry = _ignore,
) -> NetworkCheck:
    """Never raises for a network problem, so one network cannot cancel others."""
    trace, tries = Trace(url), 1
    reply: Reply | None = None
    reached = Stage.NOT_STARTED
    downgraded = False
    try:
        async with asyncio.timeout(limits.total_seconds):
            while True:
                reply = await _ask_once(platform, interface, trace, limits)
                reached = trace.progress.stage
                if reply.outcome not in _NO_ANSWER or tries == limits.tries:
                    break
                tries += 1
                on_retry(Retry(interface.name, reply.message, tries, limits.tries))
                await asyncio.sleep(limits.first_wait * 2.0 ** (tries - 2))
                downgraded |= trace.downgraded
                trace = Trace(url)
    except TimeoutError:
        # The reason of an earlier try says more than "no time left", unless this
        # try got further: then what stopped the earlier one works again.
        if reply is None or trace.progress.stage > reached:
            reply = out_of_time(trace)
    # A try that failed may already have used the http address.
    downgraded |= trace.downgraded
    reply = await find_cause(platform, interface, reply)
    return NetworkCheck(interface, replace(reply, downgraded=downgraded), tries)


def _left_behind(interface: NetworkInterface) -> NetworkCheck:
    reply = Reply(Outcome.TIMED_OUT, "No answer yet, so Splice goes on without it")
    return NetworkCheck(interface, reply, unfinished=True)


async def _stop_waiting_after(
    seconds: float, tasks: Sequence[asyncio.Task[NetworkCheck]]
) -> None:
    """Once a network works, give the others only this long."""
    clock = asyncio.get_running_loop().time
    pending = set(tasks)
    end: float | None = None
    while pending:
        left = None if end is None else max(0.0, end - clock())
        done, pending = await asyncio.wait(
            pending, timeout=left, return_when=asyncio.FIRST_COMPLETED
        )
        if not done:
            break
        if end is None and any(task.result().reply.outcome in USABLE for task in done):
            end = clock() + seconds
    for task in pending:
        task.cancel()


async def check_link(
    platform: Platform,
    url: str,
    *,
    limits: CheckLimits | None = None,
    on_retry: OnRetry = _ignore,
    on_answer: OnAnswer = _ignore,
) -> LinkReport:
    """`on_answer` gets each network as soon as it is ready. The report has them all."""
    limits = limits or CheckLimits()
    url = url.strip()
    if not is_web_address(url):
        return invalid_url()
    platform.binder.check_support()
    interfaces = await platform.network_source.list_interfaces()

    async def check(interface: NetworkInterface) -> NetworkCheck:
        found = await check_network(platform, interface, url, limits, on_retry)
        on_answer(found)
        return found

    async with asyncio.TaskGroup() as group:
        tasks = [group.create_task(check(interface)) for interface in interfaces]
        if limits.grace_seconds is not None:
            await _stop_waiting_after(limits.grace_seconds, tasks)
    return judge(
        url,
        [
            _left_behind(interface) if task.cancelled() else task.result()
            for interface, task in zip(interfaces, tasks, strict=True)
        ],
    )
