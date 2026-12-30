"""Read addresses and reply headers. Everything here is untrusted input."""

import re
import warnings
from urllib.parse import unquote, urlsplit

from aiohttp import content_disposition_filename, parse_content_disposition

# We only ever ask for the first byte, so no other range is correct.
_FIRST_BYTE = re.compile(r"bytes 0-0/([0-9]{1,19}|\*)")
_NUMBER = re.compile(r"[0-9]{1,19}")
_HTML_TYPES = {"text/html", "application/xhtml+xml"}
_HTML_SUFFIXES = (".html", ".htm", ".xhtml")
_DEFAULT_NAME = "download"
# The usual limit of Linux file systems, in bytes.
NAME_BYTES = 255


def is_web_address(url: str) -> bool:
    """HTTP or HTTPS with a host, and no user name or password in it."""
    if not url.isprintable():
        return False
    try:
        parts = urlsplit(url)
        # Reading the port is what validates it.
        _ = parts.port
    except ValueError:
        return False
    return (
        parts.scheme in ("http", "https")
        and bool(parts.hostname)
        and "@" not in parts.netloc
        # A space in the path gets encoded later; in a host name it is a mistake.
        and " " not in parts.netloc
    )


def is_downgrade(source: str, target: str) -> bool:
    """True if a redirect leaves encryption behind."""
    return urlsplit(source).scheme == "https" and urlsplit(target).scheme == "http"


def redact_url(url: str) -> str:
    """Make an address safe to show: no query string, fragment or password."""
    parts = urlsplit(url)
    host = parts.netloc.rpartition("@")[2]
    query = "?..." if parts.query else ""
    return clean(f"{parts.scheme}://{host}{parts.path}{query}")


def clean(text: str) -> str:
    """Stop text from a server sending control codes to the terminal."""
    return "".join(character for character in text if character.isprintable())


def parse_first_byte_range(value: str) -> tuple[bool, int | None]:
    """Check `Content-Range`. Gives (valid, total size); the size may be unknown."""
    match = _FIRST_BYTE.fullmatch(value)
    if match is None:
        return False, None
    if match[1] == "*":
        return True, None
    size = int(match[1])
    # A file that has a first byte cannot be empty.
    return (True, size) if size > 0 else (False, None)


def parse_length(value: str | None) -> int | None:
    return int(value) if value and _NUMBER.fullmatch(value) else None


def is_html(content_type: str | None) -> bool:
    media_type = (content_type or "").partition(";")[0]
    return media_type.strip().lower() in _HTML_TYPES


def looks_like_html_file(url: str) -> bool:
    return unquote(urlsplit(url).path).lower().endswith(_HTML_SUFFIXES)


def safe_filename(disposition: str | None, url: str) -> str:
    """A name that is safe to create: from the server, else from the address."""
    with warnings.catch_warnings():
        # aiohttp's warning repeats the whole header. The address is our fallback.
        warnings.simplefilter("ignore")
        _, parameters = parse_content_disposition(disposition)
        offered = content_disposition_filename(parameters)
    for candidate in (offered, unquote(urlsplit(url).path)):
        name = _sanitise(candidate or "")
        if name:
            return name
    return _DEFAULT_NAME


def _sanitise(name: str) -> str:
    # Keep only the last part, so that a name can never leave its folder.
    name = clean(name.replace("\\", "/").rpartition("/")[2])
    # Leading dots would hide the file, or mean "this folder" or "the one above".
    return shorten(name.strip(". "))


def shorten(name: str, limit: int = NAME_BYTES) -> str:
    """Cut a file name to a number of bytes, keeping its ending."""
    if len(name.encode()) <= limit:
        return name
    stem, dot, suffix = name.rpartition(".")
    ending = f"{dot}{suffix}" if stem and len(suffix.encode()) <= 16 else ""
    room = limit - len(ending.encode())
    start = name.removesuffix(ending).encode()[:room]
    # Cutting bytes can split a character; "ignore" drops the broken piece.
    return start.decode(errors="ignore") + ending
