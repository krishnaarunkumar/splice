import asyncio

import pytest
from aiohttp import web
from link_fakes import networks, part, serve

from downloader.cli import build_parser
from downloader.probe.command import run_check


async def test_output_hides_query_strings(capsys: pytest.CaptureFixture[str]) -> None:
    async def handler(request: web.Request) -> web.Response:
        if request.path == "/start":
            raise web.HTTPFound("/real.bin?signature=hidden2")
        return part()

    async with serve(handler) as base:
        # run_check starts its own event loop, so it needs its own thread.
        code = await asyncio.to_thread(
            run_check, networks(2), f"{base}/start?token=hidden1"
        )
    output = capsys.readouterr().out
    assert code == 0
    assert "Result code: ready_multi" in output
    assert "net0 (Ethernet) (HTTP 206): Ranges work" in output
    assert "/real.bin?..." in output
    assert "Size: 1,000 bytes" in output
    assert "hidden" not in output


async def test_output_for_a_busy_server(capsys: pytest.CaptureFixture[str]) -> None:
    async def handler(request: web.Request) -> web.Response:
        return web.Response(status=503, headers={"Retry-After": "30"})

    async with serve(handler) as base:
        code = await asyncio.to_thread(run_check, networks(1), f"{base}/f")
    output = capsys.readouterr().out
    assert code == 1
    assert "Retry after: 30 seconds" in output


def test_invalid_address_is_not_repeated(capsys: pytest.CaptureFixture[str]) -> None:
    assert run_check(networks(1), "http://me:hunter2@example.com/") == 1
    assert "hunter2" not in capsys.readouterr().out


def test_check_command_is_known() -> None:
    args = build_parser().parse_args(["check", "http://example.com/a"])
    assert args.url == "http://example.com/a"
