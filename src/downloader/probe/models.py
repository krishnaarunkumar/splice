"""What a link check finds out. Milestone 3 plans downloads from these."""

from dataclasses import dataclass
from enum import StrEnum

from downloader.netif.models import NetworkType


class LinkResult(StrEnum):
    READY_MULTI = "ready_multi"
    SINGLE_NETWORK = "single_network"
    WEB_PAGE = "web_page"
    ACCESS_DENIED = "access_denied"
    LINK_EXPIRED_OR_MISSING = "link_expired_or_missing"
    UNREACHABLE = "unreachable"
    INVALID_URL = "invalid_url"


class SingleReason(StrEnum):
    """Why a link can only be downloaded over one network."""

    ONE_NETWORK_CONNECTED = "only one network connected"
    ONE_NETWORK_WORKED = "only one network worked"
    NO_RANGES = "no range support"
    UNKNOWN_SIZE = "unknown size"
    WRONG_CONTENT_RANGE = "wrong Content-Range"
    FILE_DIFFERS = "the size or ETag differs"


class Outcome(StrEnum):
    """What happened on one network."""

    RANGES = "ranges work"
    NO_RANGES = "no range support"
    WRONG_CONTENT_RANGE = "wrong Content-Range"
    WEB_PAGE = "web page"
    ACCESS_DENIED = "access denied"
    NOT_FOUND = "not found"
    RANGE_REFUSED = "range refused"
    TOO_MANY_REQUESTS = "too many requests"
    SERVER_BUSY = "server busy"
    SERVER_ERROR = "server error"
    OTHER_STATUS = "unexpected reply"
    TOO_MANY_REDIRECTS = "too many redirects"
    BAD_REDIRECT = "bad redirect"
    BAD_CERTIFICATE = "certificate refused"
    INVALID_REPLY = "invalid reply"
    TIMED_OUT = "timed out"
    DNS_FAILED = "DNS lookup failed"
    CONNECTION_FAILED = "connection failed"


@dataclass(frozen=True, slots=True)
class FileInfo:
    """What one network was told about the file."""

    name: str
    size: int | None
    # Only a strong ETag promises identical bytes, so only that one is compared.
    etag: str | None
    content_type: str | None
    last_modified: str | None

    @property
    def strong_etag(self) -> str | None:
        etag = self.etag
        if etag and len(etag) >= 2 and etag.startswith('"') and etag.endswith('"'):
            return etag
        return None


@dataclass(frozen=True, slots=True)
class Reply:
    """The result of asking for the link, before we know which network asked."""

    outcome: Outcome
    message: str
    # The real HTTP status, or None if no status arrived.
    status: int | None = None
    # May hold a temporary token, so print it only through redact_url().
    final_url: str | None = None
    file: FileInfo | None = None
    retry_after: str | None = None
    # A server can answer without a status, for example with a bad certificate.
    answered: bool = False


@dataclass(frozen=True, slots=True)
class NetworkCheck:
    interface_name: str
    network_type: NetworkType
    reply: Reply


@dataclass(frozen=True, slots=True)
class LinkReport:
    result: LinkResult
    explanation: str
    next_step: str
    # The original address. None if it was not valid, as it may hold a password.
    url: str | None
    checks: tuple[NetworkCheck, ...] = ()
    reason: SingleReason | None = None
    warning: str | None = None
