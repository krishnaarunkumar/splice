"""Ask for the first byte of a link over one network."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from urllib.parse import urljoin

import aiohttp

from downloader.probe.headers import (
    clean,
    is_downgrade,
    is_html,
    is_web_address,
    looks_like_html_file,
    parse_first_byte_range,
    parse_length,
    safe_filename,
)
from downloader.probe.models import FileInfo, Outcome, Reply

MAX_REDIRECTS = 10
REQUEST_HEADERS: Mapping[str, str] = {
    "Range": "bytes=0-0",
    # Compression would change which bytes the range refers to.
    "Accept-Encoding": "identity",
}
_REDIRECTS = {301, 302, 303, 307, 308}
_STATUS_REPLIES: Mapping[int, tuple[Outcome, str]] = {
    401: (Outcome.ACCESS_DENIED, "The server asks for a login"),
    403: (Outcome.ACCESS_DENIED, "The server refused access"),
    404: (Outcome.NOT_FOUND, "The server has no file at this address"),
    410: (Outcome.NOT_FOUND, "The file has been removed from the server"),
    416: (
        Outcome.RANGE_REFUSED,
        "The server refused to send the first byte; the file may be empty",
    ),
    429: (
        Outcome.TOO_MANY_REQUESTS,
        "The server got too many requests, try again later",
    ),
    500: (Outcome.SERVER_ERROR, "The server had an error of its own"),
    503: (Outcome.SERVER_BUSY, "The server is busy, try again later"),
}


@dataclass(slots=True)
class Trace:
    """How far a request got, for when it fails or runs out of time."""

    url: str
    redirects: int = 0
    downgraded: bool = False


def _status_reply(status: int) -> tuple[Outcome, str]:
    if status in _STATUS_REPLIES:
        return _STATUS_REPLIES[status]
    if status >= 500:
        return Outcome.SERVER_ERROR, f"The server had an error (HTTP {status})"
    return Outcome.OTHER_STATUS, f"The server answered HTTP {status}, not the file"


async def _read_file_reply(
    response: aiohttp.ClientResponse, original_url: str, final_url: str
) -> Reply:
    """Understand a 200 or 206 reply."""
    headers = response.headers
    content_type = headers.get("Content-Type")
    encoding = headers.get("Content-Encoding", "identity").strip().lower()
    size: int | None = None

    if is_html(content_type) and not looks_like_html_file(original_url):
        outcome = Outcome.WEB_PAGE
        message = "The server sent a web page, not a file"
    elif response.status == 200:
        outcome = Outcome.NO_RANGES
        message = "The server ignores ranges and sends the whole file"
        # A compressed length is not the size of the file.
        if encoding == "identity":
            size = parse_length(headers.get("Content-Length"))
    else:
        ranges = headers.getall("Content-Range", [])
        valid, size = parse_first_byte_range(ranges[0] if len(ranges) == 1 else "")
        length = headers.get("Content-Length")
        # One byte at most. The body is read only after the headers look right,
        # so that nothing is ever decompressed.
        if (
            valid
            and encoding == "identity"
            and length in (None, "1")
            and await response.content.read(1)
        ):
            outcome, message = Outcome.RANGES, "Ranges work"
        else:
            outcome, size = Outcome.WRONG_CONTENT_RANGE, None
            message = "The server's partial reply does not match the request"

    etag = headers.get("ETag")
    modified = headers.get("Last-Modified")
    file = FileInfo(
        name=safe_filename(headers.get("Content-Disposition"), final_url),
        size=size,
        etag=clean(etag) if etag else None,
        content_type=clean(content_type) if content_type else None,
        last_modified=clean(modified) if modified else None,
    )
    return Reply(
        outcome,
        message,
        status=response.status,
        final_url=final_url,
        file=None if outcome is Outcome.WEB_PAGE else file,
        answered=True,
    )


class _DroppedError(aiohttp.ClientConnectionError):
    """The connection ended before the reply began."""


async def _ask_only_once(
    request: aiohttp.ClientRequest, handler: aiohttp.ClientHandlerType
) -> aiohttp.ClientResponse:
    """aiohttp quietly repeats a GET whose connection was dropped. Our callers count
    and show their tries, so it gets an error that it does not repeat."""
    try:
        return await handler(request)
    except aiohttp.ClientConnectorError:
        # There was no connection yet. aiohttp does not repeat these.
        raise
    except (aiohttp.ClientOSError, aiohttp.ServerDisconnectedError) as error:
        raise _DroppedError from error


async def _follow(session: aiohttp.ClientSession, trace: Trace) -> Reply:
    """Redirects are followed here, because aiohttp would read their bodies."""
    original_url = trace.url
    while True:
        response = await session.get(
            trace.url,
            headers=REQUEST_HEADERS,
            allow_redirects=False,
            middlewares=(_ask_only_once,),
        )
        try:
            status = response.status
            location = response.headers.get("Location")
            if status in (200, 206):
                return await _read_file_reply(response, original_url, trace.url)
            if status not in _REDIRECTS or location is None:
                outcome, message = _status_reply(status)
                retry_after = response.headers.get("Retry-After")
                return Reply(
                    outcome,
                    message,
                    status=status,
                    final_url=trace.url,
                    retry_after=clean(retry_after)[:100] if retry_after else None,
                    answered=True,
                )
            if trace.redirects == MAX_REDIRECTS:
                return Reply(
                    Outcome.TOO_MANY_REDIRECTS,
                    f"The server redirected more than {MAX_REDIRECTS} times",
                    status=status,
                    final_url=trace.url,
                    answered=True,
                )
            target = urljoin(trace.url, location)
            if not is_web_address(target):
                return _bad_redirect(status, trace.url)
            if is_downgrade(trace.url, target):
                # Remembered even if a later redirect goes back to https: whoever
                # can change the http reply also chooses where that one leads.
                trace.downgraded = True
            trace.url = target
            trace.redirects += 1
        finally:
            # close(), not release(): the rest of the body must never be read.
            response.close()


def _bad_redirect(status: int | None, url: str) -> Reply:
    return Reply(
        Outcome.BAD_REDIRECT,
        "The server redirected to an address that cannot be used",
        status=status,
        final_url=url,
        answered=True,
    )


def failure(trace: Trace, outcome: Outcome, message: str) -> Reply:
    """A request that ended without a final reply."""
    if trace.redirects:
        message = f"The server redirected, but then: {message[0].lower()}{message[1:]}"
    return Reply(
        outcome,
        message,
        final_url=trace.url,
        answered=trace.redirects > 0,
        downgraded=trace.downgraded,
    )


async def request_link(session: aiohttp.ClientSession, trace: Trace) -> Reply:
    reply = await _request(session, trace)
    return replace(reply, downgraded=trace.downgraded)


async def _request(session: aiohttp.ClientSession, trace: Trace) -> Reply:
    """Ask for trace.url and say what happened. Error texts may hold the address,
    so they are never copied into a message."""
    try:
        return await _follow(session, trace)
    except TimeoutError:
        return failure(trace, Outcome.TIMED_OUT, "No answer in time")
    except aiohttp.ClientConnectorDNSError:
        return failure(trace, Outcome.DNS_FAILED, "The server's name was not found")
    except aiohttp.ClientConnectorCertificateError:
        return Reply(
            Outcome.BAD_CERTIFICATE,
            "The server's security certificate was not accepted",
            final_url=trace.url,
            answered=True,
        )
    except aiohttp.ClientResponseError:
        return Reply(
            Outcome.INVALID_REPLY,
            "The server's reply was not valid HTTP",
            final_url=trace.url,
            answered=True,
        )
    except _DroppedError:
        return failure(
            trace,
            Outcome.CONNECTION_FAILED,
            "The connection was dropped before an answer came",
        )
    except (aiohttp.ClientError, OSError) as error:
        return failure(
            trace,
            Outcome.CONNECTION_FAILED,
            f"The connection failed ({type(error).__name__})",
        )
    except ValueError:
        # aiohttp is stricter than we are about some host names.
        return _bad_redirect(None, trace.url)
