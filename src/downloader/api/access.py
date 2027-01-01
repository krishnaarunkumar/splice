"""Who may talk to the server: only a logged-in page of the server itself.

Any website that the user opens can send requests to 127.0.0.1, and any user of this
computer can connect to it. These checks keep both out.
"""

from collections.abc import Container
from dataclasses import dataclass
from http import HTTPStatus

from aiohttp import hdrs, web
from aiohttp.typedefs import Handler, Middleware

from downloader.api.errors import RequestError, RequestErrorCode
from downloader.store.logins import SESSION_SECONDS, LoginStore

COOKIE = "splice_session"
MOST_BYTES = 64 * 1024
# Every program on 127.0.0.1 gets the cookies of all the others, whatever their port.
MOST_HEADER_BYTES = 64 * 1024
# aiohttp refuses more than this before our code runs, with a reply that helps nobody.
# Browsers keep about 180 cookies of 4 KB for an address, so they stay below it.
MOST_PARSED_BYTES = 1024 * 1024
TOO_MANY_COOKIES = (
    "This browser sends too many cookies. Other programs on this computer saved them "
    "for the same address."
)
CLEAR_COOKIES = (
    "Clear the cookies for this address in the settings of the browser, and try again."
)
# These change nothing, so they need no Origin. Browsers often send none with them.
_READING = {hdrs.METH_GET, hdrs.METH_HEAD}

HEADERS = {
    # Only our own files, and no scripts or styles inside the HTML. Other sites cannot
    # put the page in a frame and trick the user into clicking on it.
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; "
        "img-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; "
        "frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    # The address of the login page holds a token.
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cache-Control": "no-store",
}


async def add_headers(_: web.Request, response: web.StreamResponse) -> None:
    response.headers.update(HEADERS)


def has_too_many_cookies(request: web.Request) -> bool:
    """Counts all headers, but only cookies can make them this large in a browser."""
    size = sum(len(name) + len(value) for name, value in request.raw_headers)
    return size > MOST_HEADER_BYTES


@dataclass(frozen=True, slots=True)
class Access:
    port: int
    logins: LoginStore

    async def browser_of(self, request: web.Request) -> str | None:
        """The ID of the browser if it is logged in, or None."""
        return await self.logins.browser_of(request.cookies.get(COOKIE, ""))

    async def log_in(self, response: web.Response, browser: str | None) -> None:
        response.set_cookie(
            COOKIE,
            await self.logins.new_session(browser),
            max_age=SESSION_SECONDS,
            # Scripts cannot read it, and other sites cannot make the browser send it.
            httponly=True,
            samesite="Strict",
        )

    async def check(self, request: web.Request, *, is_public: bool) -> None:
        """In this order, so that a stranger learns as little as possible."""
        host = self._check_host(request)
        _check_origin(request, host)
        # The public pages say it themselves, as a page for people.
        if not is_public and has_too_many_cookies(request):
            raise RequestError(
                HTTPStatus.REQUEST_HEADER_FIELDS_TOO_LARGE,
                RequestErrorCode.TOO_MANY_COOKIES,
                TOO_MANY_COOKIES,
                CLEAR_COOKIES,
            )
        if not is_public and await self.browser_of(request) is None:
            raise RequestError(
                HTTPStatus.UNAUTHORIZED,
                RequestErrorCode.NOT_LOGGED_IN,
                "This browser is not logged in.",
                "Run `splice login` in a terminal and open the link.",
            )
        _check_body(request)

    def _check_host(self, request: web.Request) -> str:
        """An outside name that points to 127.0.0.1 would otherwise count as us."""
        # Not request.host: without this header, it asks the system for a name.
        hosts = request.headers.getall(hdrs.HOST, [])
        if len(hosts) != 1 or hosts[0] not in (
            f"127.0.0.1:{self.port}",
            f"localhost:{self.port}",
        ):
            raise RequestError(
                HTTPStatus.FORBIDDEN,
                RequestErrorCode.WRONG_HOST,
                "Splice does not answer under this address.",
                f"Open http://127.0.0.1:{self.port} instead.",
            )
        return hosts[0]


def _check_origin(request: web.Request, host: str) -> None:
    """Browsers say which site a request comes from, and sites cannot change that."""
    origins = request.headers.getall(hdrs.ORIGIN, [])
    # A WebSocket begins as a GET, but other sites could read it without this check.
    is_reading = request.method in _READING and hdrs.UPGRADE not in request.headers
    if not origins and is_reading:
        return
    if origins != [f"http://{host}"]:
        raise RequestError(
            HTTPStatus.FORBIDDEN,
            RequestErrorCode.WRONG_ORIGIN,
            "This request does not come from the Splice page.",
        )


def _check_body(request: web.Request) -> None:
    if (request.content_length or 0) > MOST_BYTES:
        # Without a length, aiohttp counts while it reads.
        raise web.HTTPRequestEntityTooLarge(MOST_BYTES, request.content_length or 0)
    if request.body_exists and request.content_type != "application/json":
        raise RequestError(
            HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
            RequestErrorCode.NOT_JSON,
            "The body has to be application/json.",
        )


def only_allowed(access: Access, public_routes: Container[str | None]) -> Middleware:
    @web.middleware
    async def check(request: web.Request, handler: Handler) -> web.StreamResponse:
        # The route and not the path, because a path can be written in many ways.
        is_public = request.match_info.route.name in public_routes
        await access.check(request, is_public=is_public)
        return await handler(request)

    return check
