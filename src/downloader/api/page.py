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
# Everything else needs the cookie. These two show nothing about the downloads.
PUBLIC_ROUTES = frozenset({HOME, LOGIN})

_PAGE = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width">
<title>Splice</title>
<h1>Splice</h1>
<p>{text}</p>
</html>
"""
_NOT_BUILT = (
    "Splice is running and you are logged in, but this copy has no dashboard. Run "
    "<code>make build</code> and start Splice again."
)
_NOT_LOGGED_IN = (
    "This browser is not logged in. Run <code>splice login</code> in a terminal and "
    "open the link that it prints."
)
_OLD_LINK = (
    "This login link was already used, or it is too old. Run <code>splice login</code> "
    "in a terminal to get a new one."
)


def _page(text: str, status: int = HTTPStatus.OK) -> web.Response:
    return web.Response(
        text=_PAGE.format(text=text), content_type="text/html", status=status
    )


def _too_many_cookies() -> web.Response:
    return _page(
        f"{TOO_MANY_COOKIES} {CLEAR_COOKIES}",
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
            # With the cookie, like everything else. The short pages need no files.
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
