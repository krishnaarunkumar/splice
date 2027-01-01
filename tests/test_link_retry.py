"""Asking again when a network gets no answer, and telling the user why."""

import asyncio
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.abc import ResolveResult
from engine_fakes import (
    FileServer,
    bench,
    check_saved,
    downloading,
    is_check,
    random_file,
)
from link_fakes import networks, part, serve, source_address

from downloader.engine.command import run_get
from downloader.engine.local_linux import linux_system
from downloader.engine.manage import run_continue
from downloader.engine.member import NetworkStatus
from downloader.engine.models import DownloadRequest
from downloader.engine.replace import run_replace_link
from downloader.netif.resolver import DnsLookupError, InterfaceResolver
from downloader.probe.checker import check_link
from downloader.probe.command import run_check
from downloader.probe.models import CheckLimits, LinkResult, Outcome, Retry

SECOND = source_address(1)
QUICK = CheckLimits(total_seconds=5, connect_seconds=0.2, first_wait=0.01)


def drop(request: web.Request) -> web.Response:
    assert request.transport is not None
    request.transport.abort()
    return web.Response()


async def test_network_that_fails_once_then_works() -> None:
    asked: Counter[str | None] = Counter()
    retries: list[Retry] = []

    async def handler(request: web.Request) -> web.Response:
        asked[request.remote] += 1
        if request.remote == SECOND and asked[SECOND] == 1:
            return drop(request)
        return part()

    async with serve(handler) as base:
        report = await check_link(
            networks(3), f"{base}/f", limits=QUICK, on_retry=retries.append
        )
    assert report.result is LinkResult.READY_MULTI
    assert report.explanation.startswith("3 of 3")
    assert [check.tries for check in report.checks] == [1, 2, 1]
    assert sorted(asked.values()) == [1, 1, 2]
    assert [(retry.interface_name, retry.next_try) for retry in retries] == [
        ("net1", 2)
    ]


@pytest.mark.parametrize("hangs", [True, False])
@pytest.mark.parametrize("failures", [1, 2, 3])
async def test_failed_or_stuck_connection_is_tried_again(
    monkeypatch: pytest.MonkeyPatch, hangs: bool, failures: int
) -> None:
    lookups = 0

    async def resolve(
        _: InterfaceResolver, host: str, port: int = 0, family: int = 0
    ) -> list[ResolveResult]:
        nonlocal lookups
        lookups += 1
        if lookups <= failures:
            if hangs:
                await asyncio.sleep(60)
            raise DnsLookupError("no answer")
        return [
            ResolveResult(
                hostname=host, host="127.0.0.1", port=port, family=2, proto=0, flags=0
            )
        ]

    async def handler(_: web.Request) -> web.Response:
        return part()

    monkeypatch.setattr(InterfaceResolver, "resolve", resolve)
    async with serve(handler) as base:
        url = base.replace("127.0.0.1", "files.test")
        report = await check_link(networks(1), url, limits=QUICK)
    (check,) = report.checks
    if failures < 3:
        assert check.reply.outcome is Outcome.RANGES
        assert check.tries == lookups == failures + 1
    else:
        assert check.reply.outcome is Outcome.DNS_FAILED
        assert ("no answer in time" in check.reply.message) is hangs
        assert check.tries == lookups == 3


@pytest.mark.parametrize("status", [200, 401, 403, 404, 410, 416, 429, 500, 503])
async def test_real_answers_are_never_asked_for_again(status: int) -> None:
    asked = 0

    async def handler(_: web.Request) -> web.Response:
        nonlocal asked
        asked += 1
        return web.Response(status=status, content_type="text/html")

    async with serve(handler) as base:
        report = await check_link(networks(1), f"{base}/f", limits=QUICK)
    assert asked == 1
    assert report.checks[0].tries == 1


async def test_all_tries_share_one_time_limit() -> None:
    asked = 0

    async def handler(request: web.Request) -> web.Response:
        nonlocal asked
        asked += 1
        if asked == 1:
            return drop(request)
        await asyncio.sleep(60)
        return part()

    limits = CheckLimits(total_seconds=0.4, first_wait=0.01)
    async with serve(handler) as base:
        started = time.monotonic()
        report = await check_link(networks(1), f"{base}/f", limits=limits)
        assert time.monotonic() - started < 2
    assert asked == 2
    # The first reason is the useful one.
    assert report.checks[0].reply.outcome is Outcome.CONNECTION_FAILED


async def test_connected_but_slow_server_is_not_interrupted() -> None:
    asked = 0

    async def handler(_: web.Request) -> web.Response:
        nonlocal asked
        asked += 1
        await asyncio.sleep(3 * QUICK.connect_seconds)
        return part()

    async with serve(handler) as base:
        report = await check_link(networks(1), f"{base}/f", limits=QUICK)
    assert report.result is LinkResult.SINGLE_NETWORK
    assert asked == 1


@pytest.mark.parametrize("answer", [part, lambda: web.Response(status=404)])
async def test_only_a_working_network_ends_the_wait(
    answer: Callable[[], web.Response],
) -> None:
    async def handler(request: web.Request) -> web.Response:
        if request.remote == SECOND:
            await asyncio.sleep(0.6)
            return part()
        return answer()

    limits = CheckLimits(total_seconds=5, grace_seconds=0.1)
    async with serve(handler) as base:
        report = await check_link(networks(2), f"{base}/f", limits=limits)
    works = answer is part
    assert report.checks[1].unfinished is works
    assert report.result is LinkResult.SINGLE_NETWORK


async def test_late_network_joins_the_download(tmp_path: Path) -> None:
    """It hangs, then fails once more, then works, and nobody waits for it."""
    checks = 0
    notes: list[str | None] = []

    async def trick(request: web.Request, network: int) -> web.Response | None:
        nonlocal checks
        if network == 0 or not is_check(request):
            return None
        checks += 1
        if checks == 1:
            await asyncio.sleep(60)
        if checks == 2:
            return drop(request)
        late = download.progress().networks[1]
        assert late.status is NetworkStatus.CHECKING
        notes.append(late.note)
        return None

    server = FileServer(random_file(), trick, pause={0: 0.01})
    async with downloading(server, tmp_path) as (download, told):
        check_saved(await download.run(), server)
        assert download.progress().networks[1].pieces > 0
    assert checks == 3
    assert notes[0] is not None
    assert "Trying again (2 of 3)" in notes[0]
    assert "  net1: No answer yet, so Splice goes on without it" in "\n".join(told)
    assert not any("Only one of your networks" in text for text in told)


Action = Callable[[], int]


async def in_thread(action: Action) -> int:
    return await asyncio.to_thread(action)


async def test_check_command_shows_retries_and_reasons(
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def handler(request: web.Request) -> web.Response:
        return drop(request) if request.remote == SECOND else part()

    async with serve(handler) as base:
        code = await in_thread(lambda: run_check(networks(2), f"{base}/f?token=hidden"))
    output = capsys.readouterr()
    assert code == 0
    assert "net1 (Ethernet): The connection was dropped before an answer" in output.out
    assert "(tried 3 times)" in output.out
    assert "Trying again (2 of 3)..." in output.err
    assert "Trying again (3 of 3)..." in output.err
    assert "hidden" not in output.out + output.err


@pytest.mark.parametrize("one_works", [True, False])
async def test_get_shows_the_reason_for_each_network(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], one_works: bool
) -> None:
    server = FileServer(random_file())

    async def trick(request: web.Request, network: int) -> web.Response | None:
        if network == 0:
            return None if one_works else web.Response(status=500)
        return drop(request) if network == 1 else web.Response(status=404)

    server.trick = trick
    (tmp_path / "files").mkdir()
    local = linux_system(tmp_path / "state")
    async with serve(server.handle) as base:
        request = DownloadRequest(f"{base}/f?token=hidden", tmp_path / "files")
        code = await in_thread(lambda: run_get(networks(3), local, request))
    output = capsys.readouterr()
    assert code == (0 if one_works else 1)
    assert (
        "  net1: The connection was dropped before an answer came. Trying" in output.out
    )
    reasons = output.out.partition("These networks did not work:\n")[2].splitlines()
    reasons = reasons[: 2 if one_works else 3]
    if not one_works:
        assert reasons.pop(0).startswith("  net0: ")
    assert reasons[0].startswith("  net1: The connection was dropped")
    assert reasons[0].endswith("(tried 3 times)")
    assert reasons[1].startswith("  net2: ")
    assert "tried" not in reasons[1]
    assert "hidden" not in output.out + output.err


async def test_resume_and_replace_link_show_the_reasons(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    server = FileServer(random_file(), pause={0: 0.003, 1: 0.003})
    async with bench(server, tmp_path) as item:
        await item.pause_early()
        before = await item.record()

        async def trick(request: web.Request, _: int) -> web.Response:
            return drop(request)

        server.trick = trick
        url = before.request.url
        for action in (
            lambda: run_replace_link(item.platform, item.local, item.number, url),
            lambda: run_continue(item.platform, item.local, item.number, retry=False),
        ):
            capsys.readouterr()
            assert await in_thread(action) == 1
            output = capsys.readouterr()
            assert "Trying again (2 of 3)..." in output.out
            for name in ("net0", "net1"):
                assert f"  {name}: The connection was dropped" in output.out
            assert output.out.count("(tried 3 times)") == 2
            assert "No network got an answer" in output.err
        assert (await item.record()).part == before.part
