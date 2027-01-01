"""`splice add` gives a download to the running server."""

import os
from pathlib import Path

import pytest
from api_fakes import browsing
from engine_fakes import FileServer, random_file

from downloader import cli
from downloader.api.add import AddRequest, add_download, run_add
from downloader.api.server import ServerError
from downloader.engine.local_linux import linux_system
from downloader.engine.models import Checksum


async def test_the_server_downloads_it(tmp_path: Path) -> None:
    files = FileServer(random_file())
    async with browsing(tmp_path, files) as browser:
        local = linux_system(tmp_path / "state")
        url = f"{browser.files}/file.bin?token=hidden"
        number = await add_download(local, AddRequest(url, browser.folder))
        found = await browser.until_state(number, "completed")
        # The server runs it, so the page gets its speed.
        assert found["in_terminal"] is False
    assert (tmp_path / "files" / "file.bin").read_bytes() == files.data


async def test_its_login_ends_at_once_and_disturbs_nobody(tmp_path: Path) -> None:
    async with browsing(tmp_path, FileServer(random_file())) as browser:
        made: list[str] = []
        logins = type(browser.server.store.logins)
        new_session = logins.new_session

        async def remember(self: object, name: str | None = None) -> str:
            made.append(await new_session(self, name))  # type: ignore[arg-type]
            return made[-1]

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(logins, "new_session", remember)
            local = linux_system(tmp_path / "state")
            await add_download(local, AddRequest(f"{browser.files}/a", browser.folder))
        (cookie,) = made
        assert await browser.server.store.logins.browser_of(cookie) is None
        # The page is still logged in.
        await browser.ask("GET", "/api/downloads")


async def test_errors_of_the_server_are_shown(tmp_path: Path) -> None:
    async with browsing(tmp_path, FileServer(b"")) as browser:
        local = linux_system(tmp_path / "state")
        with pytest.raises(ServerError, match="folder"):
            await add_download(
                local, AddRequest(f"{browser.files}/a", tmp_path / "missing")
            )
        with pytest.raises(ServerError):
            await add_download(local, AddRequest("ftp://host/a", browser.folder))
        assert (await browser.ask("GET", "/api/downloads"))["downloads"] == []


def test_without_a_server(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run_add(linux_system(tmp_path), AddRequest("http://host/a")) == 1
    assert "`splice serve`" in capsys.readouterr().err


def test_what_is_sent(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    sent: list[AddRequest] = []

    def remember(_: object, request: AddRequest) -> int:
        sent.append(request)
        return 0

    monkeypatch.setattr(cli, "run_add", remember)
    monkeypatch.chdir(tmp_path)
    digest = "ab" * 32
    options = ["--folder", "new", "--networks", "wlan0,usb0", "--checksum", digest]
    assert cli.main(["add", "http://host/a", *options]) == 0
    assert cli.main(["add", "http://host/a"]) == 0
    full, short = sent
    assert full.checksum == Checksum("sha256", digest)
    # Relative to this terminal, and not to the server.
    assert full.body() == {
        "url": "http://host/a",
        "folder": os.path.join(tmp_path, "new"),
        "networks": ("wlan0", "usb0"),
        "checksum": f"sha256:{digest}",
    }
    assert short.body() == {"url": "http://host/a", "networks": None}
