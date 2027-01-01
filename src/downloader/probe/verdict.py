"""Turn what each network saw into one result."""

from collections.abc import Sequence
from dataclasses import replace

from downloader.probe.models import (
    LinkReport,
    LinkResult,
    NetworkCheck,
    Outcome,
    SingleReason,
)

DOWNLOADABLE = {LinkResult.READY_MULTI, LinkResult.SINGLE_NETWORK}
USABLE = {Outcome.RANGES, Outcome.NO_RANGES, Outcome.WRONG_CONTENT_RANGE}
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


# When no network got an answer, and all for the same reason.
_NO_ANSWER: dict[Outcome, tuple[str, str]] = {
    Outcome.NO_INTERNET: (
        "No connected network reaches the internet right now.",
        "Check the Wi-Fi, cable or phone, or restart the router. Then check again.",
    ),
    Outcome.DNS_FAILED: (
        "The DNS lookup failed, so the address of the server is not known.",
        "Wait a minute and check again. If it stays like this, restart the router or "
        "set another DNS server for the network.",
    ),
    Outcome.NAME_NOT_FOUND: (
        "No server with the name in this link was found.",
        "Check the link for typing mistakes, or get a new one.",
    ),
    Outcome.NOT_CONNECTED: (
        "No connection to the server was possible. It may be down.",
        "Check again later, or find another link to the same file.",
    ),
    Outcome.TIMED_OUT: (
        "The server was reached, but is too slow to answer.",
        "Wait a while and check again, or find another link to the same file.",
    ),
}


def downgrade_warning(*, has_checksum: bool) -> str:
    text = (
        "This https link redirects to http, which is not encrypted. Others on the way "
        "can see the file and even change it."
    )
    if has_checksum:
        return f"{text} Your checksum will show at the end if it was changed."
    return (
        f"{text} Splice cannot notice that without a checksum. Look for one on an "
        "https page and give it when you start the download, or find a link that "
        "stays on https."
    )


def tries_text(check: NetworkCheck) -> str:
    return f" (tried {check.tries} times)" if check.tries > 1 else ""


def failed_networks(report: LinkReport) -> list[str]:
    """One line for each network that cannot be used now, with the reason."""
    outcomes = {check.reply.outcome for check in report.checks}
    # One that sends only whole files is no use next to one that sends parts.
    good = {Outcome.RANGES} if Outcome.RANGES in outcomes else USABLE
    return [
        f"  {check.interface_name}: {check.reply.message}{tries_text(check)}"
        for check in report.checks
        if check.reply.outcome not in good
    ]


def judge(url: str, checks: Sequence[NetworkCheck]) -> LinkReport:
    report = _judge(url, checks)
    if report.downgraded and report.result in DOWNLOADABLE:
        # "Nothing to fix" would be wrong here.
        advice = "Use a link that stays on https, or download it with a checksum."
        return replace(report, next_step=advice)
    return report


def _judge(url: str, checks: Sequence[NetworkCheck]) -> LinkReport:
    downloadable = [c for c in checks if c.reply.outcome in USABLE]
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
            "Nothing to fix. You can download it.",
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
        explanation, next_step = _no_answer(outcomes)
    else:
        explanation = "No network is connected."
        next_step = "Connect a network, then check again."
    return LinkReport(
        LinkResult.UNREACHABLE, explanation, next_step, url, tuple(checks)
    )


def _no_answer(outcomes: set[Outcome]) -> tuple[str, str]:
    # A dead network says nothing about the link, so the others decide.
    causes = outcomes - {Outcome.NO_INTERNET} or outcomes
    if len(causes) == 1:
        (cause,) = causes
        if cause in _NO_ANSWER:
            return _NO_ANSWER[cause]
    return (
        "No network got an answer from the server.",
        "See the reason for each network, and check the link.",
    )


def invalid_url() -> LinkReport:
    return LinkReport(
        LinkResult.INVALID_URL,
        "This is not a web address that Splice can use.",
        "Give a full http:// or https:// link without a user name or password.",
        None,
    )
