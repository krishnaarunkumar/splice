"""What `splice serve` and `splice login` print, and when a browser opens."""

import sys
from pathlib import Path

import pytest
from api_fakes import browsing, busy_port
from engine_fakes import FileServer
from link_fakes import networks

from downloader.api import command
from downloader.api.command import run_login, run_serve
from downloader.engine.local_linux import linux_system


@pytest.mark.parametrize("on_screen", [True, False])
@pytest.mark.parametrize("browser", [True, False])
async def test_link_is_shown_to_people_but_not_to_logs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    on_screen: bool,
    browser: bool,
) -> None:
    opened: list[str] = []

    async def remember(link: str) -> None:
        opened.append(link)

    monkeypatch.setattr(command, "open_browser", remember)
    monkeypatch.setattr(command, "has_screen", lambda: True)
    async with browsing(tmp_path, FileServer(b"")) as page:
        monkeypatch.setattr(sys.stdout, "isatty", lambda: on_screen)
        await command._welcome(page.server, browser=browser)
    shown = capsys.readouterr().out
    assert ("token=" in shown) is on_screen
    assert ("`splice login`" in shown) is not on_screen
    assert len(opened) == browser


async def test_no_browser_without_a_screen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("DISPLAY", "WAYLAND_DISPLAY"):
        monkeypatch.delenv(name, raising=False)

    async def fail(_: str) -> None:
        raise AssertionError("a browser was opened")

    monkeypatch.setattr(command, "open_browser", fail)
    async with browsing(tmp_path, FileServer(b"")) as page:
        await command._welcome(page.server, browser=True)


def test_errors_of_the_commands(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    local = linux_system(tmp_path)
    assert run_login(local) == 1
    assert "`splice serve`" in capsys.readouterr().err
    with busy_port() as other:
        port = other.getsockname()[1]
        assert run_serve(networks(1), local, port, browser=False) == 1
    assert "--port" in capsys.readouterr().err
