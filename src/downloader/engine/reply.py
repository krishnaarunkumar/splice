"""Judge a server's reply before a single byte of its body is read."""

import re
from collections.abc import Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from enum import Enum, auto

import aiohttp

from downloader.engine.models import FileVersion, Piece, RemoteFileChangedError
from downloader.probe.headers import is_html, parse_length

_RANGE = re.compile(r"bytes ([0-9]{1,19})-([0-9]{1,19})/([0-9]{1,19})")
_REFUSED_RANGE = re.compile(r"bytes \*/([0-9]{1,19})")
# Answers that an expired temporary address gives. A redirect belongs here too:
# the address we ask was already the end of all redirects.
_ADDRESS_EXPIRED = {301, 302, 303, 307, 308, 401, 403, 404, 410}
_BUSY = {429, 503}


class FailureKind(Enum):
    """What went wrong decides what it says about the piece and the network."""

    # The server answered, but not with what we asked for.
    BAD_REPLY = auto()
    # The connection broke or stalled. The server or the network may be at fault.
    DROPPED = auto()
    # There was no connection at all.
    NO_CONNECTION = auto()
    # HTTP 429 or 503.
    BUSY = auto()
    # The address may have been a temporary one.
    ADDRESS_EXPIRED = auto()


class RequestFailedError(Exception):
    """A request that may work later or elsewhere. Workers always handle it."""

    def __init__(
        self, kind: FailureKind, message: str, retry_after: float | None = None
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.retry_after = retry_after


def parse_retry_after(value: str | None) -> float | None:
    """Seconds to wait. The header holds a number of seconds or a date."""
    if value is None:
        return None
    if (seconds := parse_length(value.strip())) is not None:
        return float(seconds)
    try:
        moment = parsedate_to_datetime(value)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return max((moment - datetime.now(UTC)).total_seconds(), 0.0)


def _version(headers: Mapping[str, str], size: int | None) -> FileVersion:
    etag = headers.get("ETag")
    strong = etag if etag and etag.startswith('"') else None
    return FileVersion(size, strong, headers.get("Last-Modified"))


def _stop_if_changed(expected: FileVersion, found: FileVersion) -> None:
    if difference := expected.difference(found):
        raise RemoteFileChangedError(difference)


def _is_encoded(headers: Mapping[str, str]) -> bool:
    return headers.get("Content-Encoding", "identity").strip().lower() != "identity"


def _bad(message: str) -> RequestFailedError:
    return RequestFailedError(FailureKind.BAD_REPLY, message)


def _check_status(status: int, headers: Mapping[str, str]) -> None:
    """Statuses that mean the same for a piece and for a whole file."""
    if status in _BUSY:
        raise RequestFailedError(
            FailureKind.BUSY,
            f"The server is busy (HTTP {status})",
            parse_retry_after(headers.get("Retry-After")),
        )
    if status in _ADDRESS_EXPIRED:
        raise RequestFailedError(
            FailureKind.ADDRESS_EXPIRED, f"The address stopped working (HTTP {status})"
        )


def check_piece_reply(
    response: aiohttp.ClientResponse, piece: Piece, expected: FileVersion
) -> None:
    """Return only if the body is exactly this piece of the expected file."""
    status, headers = response.status, response.headers
    _check_status(status, headers)
    if status == 200:
        _check_full_reply(headers, expected)
    if status == 416:
        refused = _REFUSED_RANGE.fullmatch(headers.get("Content-Range", ""))
        size = int(refused[1]) if refused else None
        _stop_if_changed(expected, _version(headers, size))
    if status != 206:
        raise _bad(f"The server answered HTTP {status} to a request for a part")

    ranges = headers.getall("Content-Range", [])
    match = _RANGE.fullmatch(ranges[0]) if len(ranges) == 1 else None
    if match is None:
        raise _bad("The server did not say which part it sent")
    start, last, size = (int(number) for number in match.groups())
    _stop_if_changed(expected, _version(headers, size))
    if (start, last) != (piece.start, piece.last):
        raise _bad("The server sent another part than the one requested")
    if _is_encoded(headers):
        raise _bad("The server compressed the part")
    if headers.get("Content-Length", str(piece.size)) != str(piece.size):
        raise _bad("The server announced a wrong length")


def _check_full_reply(headers: Mapping[str, str], expected: FileVersion) -> None:
    """A 200 reply to a range request: the file changed, or ranges were ignored.

    Always raises, so that the whole file is never read in place of a piece.
    """
    if is_html(headers.get("Content-Type")):
        # Probably the login page of a Wi-Fi network. It says nothing about the file.
        raise _bad("A web page came instead of the file")
    size = None if _is_encoded(headers) else parse_length(headers.get("Content-Length"))
    _stop_if_changed(expected, _version(headers, size))
    raise _bad("The server offered the whole file instead of a part")


def check_whole_reply(
    response: aiohttp.ClientResponse, expected: FileVersion, *, html: bool
) -> int | None:
    """For a download in one go. Gives the announced size, if there is one."""
    status, headers = response.status, response.headers
    _check_status(status, headers)
    if status != 200:
        raise _bad(f"The server answered HTTP {status}")
    if is_html(headers.get("Content-Type")) and not html:
        raise _bad("A web page came instead of the file")
    if _is_encoded(headers):
        raise _bad("The server compressed the file")
    size = parse_length(headers.get("Content-Length"))
    _stop_if_changed(expected, _version(headers, size))
    return size
