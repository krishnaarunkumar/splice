"""Login and logout and, until the dashboard is built, a short page for people."""

from http import HTTPStatus

from aiohttp import web

from downloader.api.access import (
    CLEAR_COOKIES,
    COOKIE,
    TOO_MANY_COOKIES,
    Access,
    has_too_many_cookies,
)
from downloader.api.live import LiveConnections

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
_LOGGED_IN = "Splice is running and you are logged in. The dashboard is not built yet."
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


class Pages:
    def __init__(self, access: Access, live: LiveConnections) -> None:
        self._access = access
        self._live = live

    def table(self) -> list[web.RouteDef]:
        return [
            web.get("/", self.home, name=HOME),
            # Without HEAD, because a program that only looks would use up the link.
            web.get("/login", self.login, name=LOGIN, allow_head=False),
            web.post("/api/logout", self.logout),
        ]

    async def home(self, request: web.Request) -> web.Response:
        if has_too_many_cookies(request):
            return _too_many_cookies()
        if await self._access.browser_of(request):
            return _page(_LOGGED_IN)
        return _page(_NOT_LOGGED_IN, HTTPStatus.UNAUTHORIZED)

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
