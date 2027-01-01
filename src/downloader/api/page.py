"""The dashboard, login and logout, and short pages for people who cannot see it."""

from http import HTTPStatus

from aiohttp import web

from downloader.api.access import (
    CLEAR_COOKIES,
    COOKIE,
    TOO_MANY_COOKIES,
    Access,
    has_too_many_cookies,
)
from downloader.api.errors import RequestError, RequestErrorCode
from downloader.api.live import LiveConnections
from downloader.api.static import StaticFile, StaticFiles

HOME = "home"
LOGIN = "login"
STYLE = "style"
# Everything else needs the cookie. These show nothing about the downloads.
PUBLIC_ROUTES = frozenset({HOME, LOGIN, STYLE})

_PAGE = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width">
<title>Splice</title>
<link rel="stylesheet" href="/login.css">
<h1>Splice</h1>
{text}
</html>
"""
# The colours of the dashboard. Its fonts need the login, like all of its files.
_STYLE = """:root { color-scheme: dark; background-color: #0b0807;
  background-attachment: fixed; background-image:
  radial-gradient(circle at 0 110%, #ff9a4026, #0000 60%),
  radial-gradient(circle at 100% 110%, #ff9a4026, #0000 60%),
  radial-gradient(circle at 92% 22%, #2460cf24, #0000 26%),
  radial-gradient(circle at 78% 38%, #c91d331f, #0000 24%),
  repeating-linear-gradient(#0000 0 56px, #0007 56px 58px),
  linear-gradient(#14100d, #2a211a); }
body { max-width: 48rem; margin: 0; padding: 20px max(20px, 2.8%);
  min-height: 100vh; box-sizing: border-box; color: #f3ecda;
  font: 500 1.15rem/1.4 sans-serif; text-wrap: pretty; }
h1 { margin: 0 0 32px; font-size: 2rem; }
h2 { margin: 0 0 8px; font-size: 1.6rem; line-height: 1.2; text-wrap: balance; }
p { margin: 0 0 12px; color: #cfc4b1; }
ol { margin: 20px 0 0; padding-left: 1.5em; }
li { margin-bottom: 20px; }
code { display: inline-block; padding: 4px 12px; border: 1px solid #857663;
  background: #1d1612; font: inherit; font-weight: 600;
  user-select: all; }
li code { display: table; margin-top: 8px; }
"""
_STEPS = """<ol>
<li>Open a terminal on this computer and run: <code>splice login</code></li>
<li>In this browser, open the link that it prints. It works once, for 10 minutes.</li>
</ol>"""
_NOT_BUILT = (
    "<p>Splice is running and you are logged in, but this copy has no dashboard. Run "
    "<code>make build</code> and start Splice again.</p>"
)
_NOT_LOGGED_IN = (
    "<h2>This browser is not logged in</h2>"
    f"<p>Your downloads are not affected. To see them:</p>{_STEPS}"
)
_OLD_LINK = (
    "<h2>This login link does not work any more</h2>"
    f"<p>It was already used, or it is too old. To get a new one:</p>{_STEPS}"
)


def _page(text: str, status: int = HTTPStatus.OK) -> web.Response:
    return web.Response(
        text=_PAGE.format(text=text), content_type="text/html", status=status
    )


def _too_many_cookies() -> web.Response:
    return _page(
        f"<p>{TOO_MANY_COOKIES} {CLEAR_COOKIES}</p>",
        HTTPStatus.REQUEST_HEADER_FIELDS_TOO_LARGE,
    )


def _file(file: StaticFile) -> web.Response:
    is_text = file.content_type.startswith("text/")
    return web.Response(
        body=file.body,
        content_type=file.content_type,
        charset="utf-8" if is_text else None,
    )


class Pages:
    def __init__(
        self, access: Access, live: LiveConnections, files: StaticFiles
    ) -> None:
        self._access = access
        self._live = live
        self._files = files

    def table(self) -> list[web.RouteDef]:
        return [
            web.get("/", self.home, name=HOME),
            web.get("/login.css", self.style, name=STYLE),
            # With the cookie, like everything else. The short pages need none of them.
            web.get("/assets/{name}", self.asset),
            # Without HEAD, because a program that only looks would use up the link.
            web.get("/login", self.login, name=LOGIN, allow_head=False),
            web.post("/api/logout", self.logout),
        ]

    async def home(self, request: web.Request) -> web.Response:
        if has_too_many_cookies(request):
            return _too_many_cookies()
        if await self._access.browser_of(request) is None:
            return _page(_NOT_LOGGED_IN, HTTPStatus.UNAUTHORIZED)
        index = self._files.index
        return _page(_NOT_BUILT) if index is None else _file(index)

    async def style(self, _: web.Request) -> web.Response:
        """For the short pages. A style inside the HTML is not allowed."""
        return web.Response(text=_STYLE, content_type="text/css")

    async def asset(self, request: web.Request) -> web.Response:
        file = self._files.assets.get(request.match_info["name"])
        if file is None:
            raise RequestError(
                HTTPStatus.NOT_FOUND,
                RequestErrorCode.UNKNOWN_ADDRESS,
                "There is no such file.",
                "Reload the page.",
            )
        return _file(file)

    async def login(self, request: web.Request) -> web.Response:
        # Before the token, so that the link still works after clearing them.
        if has_too_many_cookies(request):
            return _too_many_cookies()
        used = await self._access.logins.use_token(request.query.get("token", ""))
        browser = await self._access.browser_of(request)
        # Opening an old link again is harmless if this browser is logged in.
        if not used and browser is None:
            return _page(_OLD_LINK, HTTPStatus.UNAUTHORIZED)
        # The redirect also takes the token out of the address bar.
        response = web.Response(status=HTTPStatus.SEE_OTHER, headers={"Location": "/"})
        await self._access.log_in(response, browser)
        return response

    async def logout(self, request: web.Request) -> web.Response:
        """Only this browser, with all its pages. Downloads go on."""
        # None if another page of it was quicker.
        if browser := await self._access.browser_of(request):
            await self._access.logins.log_out(browser)
            self._live.look_now()
        response = web.Response(status=HTTPStatus.NO_CONTENT)
        response.del_cookie(COOKIE, httponly=True, samesite="Strict")
        return response
