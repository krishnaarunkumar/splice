"""The `splice check` command."""

import asyncio
import sys

from downloader.netif.command import flatten_errors
from downloader.netif.source import (
    Platform,
    SystemCommandError,
    UnsupportedKernelError,
)
from downloader.probe.checker import check_link
from downloader.probe.headers import redact_url
from downloader.probe.models import LinkReport, NetworkCheck, Retry
from downloader.probe.verdict import DOWNLOADABLE, downgrade_warning, tries_text


def _network_lines(check: NetworkCheck, original_url: str) -> list[str]:
    reply = check.reply
    status = f" (HTTP {reply.status})" if reply.status else ""
    lines = [
        f"{check.interface_name} ({check.network_type}){status}: {reply.message}"
        f"{tries_text(check)}"
    ]
    if reply.retry_after:
        unit = " seconds" if reply.retry_after.isdecimal() else ""
        lines.append(f"  Retry after: {reply.retry_after}{unit}")
    if reply.final_url and reply.final_url != original_url:
        lines.append(f"  Final address: {redact_url(reply.final_url)}")
    if reply.downgraded:
        lines.append("  Not encrypted: https redirected to http")
    if file := reply.file:
        size = "unknown" if file.size is None else f"{file.size:,} bytes"
        details = [
            ("File name", file.name),
            ("Size", size),
            ("Type", file.content_type),
            ("ETag", file.etag),
            ("Last modified", file.last_modified),
        ]
        lines += [f"  {label}: {value}" for label, value in details if value]
    return lines


def format_report(report: LinkReport) -> str:
    lines = [report.explanation, f"Result code: {report.result}"]
    if report.reason:
        lines.append(f"Reason: {report.reason}")
    if report.downgraded:
        lines.append(f"Warning: {downgrade_warning(has_checksum=False)}")
    if report.warning:
        lines.append(f"Warning: {report.warning}")
    lines.append(f"Next step: {report.next_step}")
    if report.url is not None:
        lines += ["", f"Address: {redact_url(report.url)}"]
        for check in report.checks:
            lines += ["", *_network_lines(check, report.url)]
    return "\n".join(lines)


def _show_retry(retry: Retry) -> None:
    # Not part of the report, so not on stdout.
    print(f"{retry.interface_name}: {retry.note}...", file=sys.stderr, flush=True)


def run_check(platform: Platform, url: str) -> int:
    """Exit code 0 means that the file can be downloaded."""
    exit_code = 1
    try:
        report = asyncio.run(check_link(platform, url, on_retry=_show_retry))
        print(format_report(report))
        exit_code = 0 if report.result in DOWNLOADABLE else 1
    except* (SystemCommandError, UnsupportedKernelError) as errors:
        for error in flatten_errors(errors):
            print(f"splice: {error}", file=sys.stderr)
    except* KeyboardInterrupt:
        exit_code = 130
    return exit_code
