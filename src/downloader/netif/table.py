"""Show networks as text."""

from collections.abc import Sequence

from downloader.netif.models import NetworkReport

HEADINGS = ("NAME", "TYPE", "IP", "GATEWAY", "INTERNET")
NO_NETWORKS = "No network with an IPv4 address and a default route was found."


def _cells(report: NetworkReport) -> tuple[str, ...]:
    interface = report.interface
    return (
        interface.name,
        interface.type,
        interface.ip,
        interface.gateway or "-",
        report.status.reachability,
    )


def format_table(reports: Sequence[NetworkReport]) -> str:
    if not reports:
        return NO_NETWORKS
    rows = [HEADINGS, *(_cells(report) for report in reports)]
    widths = [max(len(cell) for cell in column) for column in zip(*rows, strict=True)]
    lines = [
        "  ".join(
            cell.ljust(width) for cell, width in zip(row, widths, strict=True)
        ).rstrip()
        for row in rows
    ]
    # Reasons are sentences, so they go below the table and not in a column.
    reasons = [
        f"{report.interface.name}: {report.status.reason}"
        for report in reports
        if report.status.reason
    ]
    return "\n".join([*lines, "", *reasons] if reasons else lines)
