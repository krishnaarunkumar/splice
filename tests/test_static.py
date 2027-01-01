"""The built dashboard: where it is found, who may read it, and with which headers."""

import os
from importlib.resources import files
from pathlib import Path

import pytest
from api_fakes import Browser, browsing
from engine_fakes import FileServer

from downloader.api.static import StaticFiles, built_folder, load_static

INDEX = '<!doctype html><script type="module" src="/assets/index-1.js"></script>ü'
ASSETS = {
    "index-1.js": ("export {};", "text/javascript"),
    "index-2.css": ("body {}", "text/css"),
    "font-3.woff2": ("font", "font/woff2"),
    "odd-4.xyz": ("?", "application/octet-stream"),
}


@pytest.fixture
def built(tmp_path: Path) -> Path:
    """What `make build` leaves in the package, in small."""
    folder = tmp_path / "static"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text(INDEX)
    for name, (text, _) in ASSETS.items():
        (folder / "assets" / name).write_text(text)
    (tmp_path / "secret.txt").write_text("secret")
    return folder


async def get(browser: Browser, path: str) -> tuple[int, str, str]:
    async with browser.session.get(browser.server.address + path) as reply:
        return reply.status, reply.headers["Content-Type"], await reply.text()


async def test_dashboard_is_served(tmp_path: Path, built: Path) -> None:
    async with browsing(tmp_path, FileServer(b""), dashboard=built) as browser:
        assert await get(browser, "/") == (200, "text/html; charset=utf-8", INDEX)
        for name, (text, kind) in ASSETS.items():
            status, found, body = await get(browser, f"/assets/{name}")
            assert (status, found.partition(";")[0], body) == (200, kind, text)


async def test_page_may_use_only_its_own_files(tmp_path: Path, built: Path) -> None:
    async with browsing(tmp_path, FileServer(b""), dashboard=built) as browser:
        for path in ("/", "/assets/index-1.js"):
            async with browser.session.get(browser.server.address + path) as reply:
                policy = reply.headers["Content-Security-Policy"]
                assert reply.headers["X-Content-Type-Options"] == "nosniff"
            rules = dict(rule.split(" ", 1) for rule in policy.split("; "))
            assert rules["default-src"] == "'none'"
            # Nothing inline, no other sites, no `eval`.
            assert set(rules.values()) == {"'self'", "'none'"}


async def test_strangers_get_no_dashboard(tmp_path: Path, built: Path) -> None:
    async with browsing(
        tmp_path, FileServer(b""), logged_in=False, dashboard=built
    ) as stranger:
        status, _, text = await get(stranger, "/")
        assert status == 401
        assert "splice login" in text
        assert (await get(stranger, "/assets/index-1.js"))[0] == 401
        # The page for strangers brings its own style, which shows nothing.
        status, kind, style = await get(stranger, "/login.css")
        assert (status, kind) == (200, "text/css; charset=utf-8")
        assert 'href="/login.css"' in text
        assert "body" in style


@pytest.mark.parametrize(
    "name",
    ["no.js", "..%2Findex.html", "..%2F..%2Fsecret.txt", "%2Fetc%2Fpasswd", "%00"],
)
async def test_no_other_file_can_be_read(
    tmp_path: Path, built: Path, name: str
) -> None:
    async with browsing(tmp_path, FileServer(b""), dashboard=built) as browser:
        error = await browser.ask("GET", f"/assets/{name}", status=404)
        assert error["code"] == "unknown_address"


async def test_missing_build_is_explained(tmp_path: Path) -> None:
    async with browsing(tmp_path, FileServer(b"")) as browser:
        status, _, text = await get(browser, "/")
        assert status == 200
        assert "make build" in text


def test_found_from_any_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    folder = built_folder()
    assert str(folder) == os.fspath(Path(str(files("downloader"))) / "static")
    assert Path(str(folder)).is_absolute()
    assert load_static(tmp_path) == StaticFiles()
