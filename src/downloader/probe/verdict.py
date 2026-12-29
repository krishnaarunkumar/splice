"""Turn what each network saw into one result."""

from collections.abc import Sequence

from downloader.probe.models import (
    LinkReport,
    LinkResult,
    NetworkCheck,
    Outcome,
    SingleReason,
)

_DOWNLOADABLE = {Outcome.RANGES, Outcome.NO_RANGES, Outcome.WRONG_CONTENT_RANGE}
_TRY_LATER = {
    Outcome.TOO_MANY_REQUESTS,
    Outcome.SERVER_BUSY,
    Outcome.SERVER_ERROR,
}

_SINGLE: dict[SingleReason, tuple[str, str]] = {
    SingleReason.ONE_NETWORK_CONNECTED: (
        "The link works, but only one network is connected.",
        "Connect another network, such as a phone over USB, and check again.",
    ),
    SingleReason.ONE_NETWORK_WORKED: (
        "Only one of your networks can download this file in parts.",
        "See the other networks below, fix them or wait, and check again.",
    ),
    SingleReason.NO_RANGES: (
        "The server cannot send the file in parts.",
        "Download it over one network, or find another link to the same file.",
    ),
    SingleReason.UNKNOWN_SIZE: (
        "The server does not say how large the file is, so it cannot be split.",
        "Download it over one network, or check again later.",
    ),
    SingleReason.WRONG_CONTENT_RANGE: (
        "The server answers range requests wrongly, so parts cannot be trusted.",
        "Download it over one network as a whole, and verify the file afterwards.",
    ),
    SingleReason.FILE_DIFFERS: (
        "The networks were offered files that differ in size or ETag.",
        "Check again later. If it stays, download over one network only, "
        "or use a link to one fixed server.",
    ),
}

_NO_FILE: dict[LinkResult, tuple[str, str]] = {
    LinkResult.ACCESS_DENIED: (
        "The server answered, but does not allow this download.",
        "Sign in on the site in your browser and copy a fresh direct link. "
        "The old one may have expired.",
    ),
    LinkResult.LINK_EXPIRED_OR_MISSING: (
        "The server answered, but the file is not there.",
        "Get a new link from the page where you found this one.",
    ),
    LinkResult.WEB_PAGE: (
        "This address gives a web page, not a file.",
        "Open it in a browser and copy the link of the download button.",
    ),
}


def judge(url: str, checks: Sequence[NetworkCheck]) -> LinkReport:
    downloadable = [c for c in checks if c.reply.outcome in _DOWNLOADABLE]
    if not downloadable:
        return _no_file(url, checks)

    files = [c.reply.file for c in downloadable if c.reply.file]
    sizes = {file.size for file in files if file.size is not None}
    etags = {file.strong_etag for file in files if file.strong_etag}
    # Even if most networks agree, mixing parts of two files would corrupt it.
    if len(sizes) > 1 or len(etags) > 1:
        return _single(url, checks, SingleReason.FILE_DIFFERS)

    ranged = [
        c.reply.file
        for c in downloadable
        if c.reply.outcome is Outcome.RANGES
        and c.reply.file
        and c.reply.file.size is not None
    ]
    if len(ranged) >= 2:
        warning = None
        if any(file.strong_etag is None for file in ranged):
            warning = (
                "Without a strong ETag from every network, only the sizes "
                "could be compared, not the content."
            )
        return LinkReport(
            LinkResult.READY_MULTI,
            f"{len(ranged)} of {len(checks)} networks can download parts of this file.",
            "Nothing to fix. Downloading itself is not built yet.",
            url,
            tuple(checks),
            warning=warning,
        )
    return _single(url, checks, _single_reason(checks, len(ranged)))


def _single_reason(checks: Sequence[NetworkCheck], ranged: int) -> SingleReason:
    """Why fewer than two networks can download parts of the same file."""
    if ranged:
        if len(checks) == 1:
            return SingleReason.ONE_NETWORK_CONNECTED
        return SingleReason.ONE_NETWORK_WORKED
    outcomes = {check.reply.outcome for check in checks}
    if Outcome.NO_RANGES in outcomes:
        return SingleReason.NO_RANGES
    if Outcome.RANGES in outcomes:
        return SingleReason.UNKNOWN_SIZE
    return SingleReason.WRONG_CONTENT_RANGE


def _single(
    url: str, checks: Sequence[NetworkCheck], reason: SingleReason
) -> LinkReport:
    explanation, next_step = _SINGLE[reason]
    return LinkReport(
        LinkResult.SINGLE_NETWORK,
        explanation,
        next_step,
        url,
        tuple(checks),
        reason=reason,
    )


def _no_file(url: str, checks: Sequence[NetworkCheck]) -> LinkReport:
    outcomes = {check.reply.outcome for check in checks}
    for outcome, result in (
        (Outcome.ACCESS_DENIED, LinkResult.ACCESS_DENIED),
        (Outcome.NOT_FOUND, LinkResult.LINK_EXPIRED_OR_MISSING),
        (Outcome.WEB_PAGE, LinkResult.WEB_PAGE),
    ):
        if outcome in outcomes:
            explanation, next_step = _NO_FILE[result]
            return LinkReport(result, explanation, next_step, url, tuple(checks))

    answered = [check.reply for check in checks if check.reply.answered]
    if answered:
        # Several networks often get the same answer; say it once.
        messages = dict.fromkeys(reply.message for reply in answered)
        explanation = "The server answered, but did not send the file. " + " ".join(
            f"{message}." for message in messages
        )
        if any(reply.outcome in _TRY_LATER for reply in answered):
            next_step = "Wait a while and check again."
        else:
            next_step = "Check that the link is right, or get a new one."
    elif checks:
        explanation = "No network got an answer from the server."
        next_step = (
            "Run `splice networks` to test your connections, and check the link."
        )
    else:
        explanation = "No network is connected."
        next_step = "Connect a network, then check again."
    return LinkReport(
        LinkResult.UNREACHABLE, explanation, next_step, url, tuple(checks)
    )


def invalid_url() -> LinkReport:
    return LinkReport(
        LinkResult.INVALID_URL,
        "This is not a web address that Splice can use.",
        "Give a full http:// or https:// link without a user name or password.",
        None,
    )
