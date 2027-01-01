"""Turn what the engine knows into JSON."""

from collections.abc import Sequence
from itertools import groupby
from typing import Any

from downloader.api.errors import error_fields
from downloader.api.networks import NetworkView
from downloader.engine.downloader import NetworkProgress
from downloader.engine.manager import DownloadView
from downloader.engine.pieces import PieceMap, ShownPiece
from downloader.engine.states import RUNNING_STATES, DownloadState
from downloader.probe.headers import redact_url, safe_filename
from downloader.probe.models import LinkReport, NetworkCheck, Outcome
from downloader.probe.verdict import USABLE, downgrade_warning
from downloader.store.models import DownloadRecord
from downloader.store.settings import Settings

type Json = dict[str, Any]
# First piece, how many, state, and the number of the network or null.
type PieceRun = tuple[int, int, int, int | None]


def network_fields(view: NetworkView) -> Json:
    record, report = view.record, view.report
    interface = report.interface if report else None
    return {
        "id": record.id,
        "label": record.identity.label,
        "recognised": record.identity.recognised,
        # For one that is not connected, the interface that it had last.
        "name": interface.name if interface else record.name,
        "type": interface.type if interface else record.type,
        "connected": interface is not None,
        "ip": interface.ip if interface else None,
        "reachability": report.status.reachability if report else None,
        "reason": report.status.reason if report else None,
        "color": view.seat.color if view.seat else None,
        "pattern": view.seat.pattern if view.seat else None,
        "limit": {
            "daily_bytes": record.daily_limit,
            "used_today": view.used_today,
            # Honest until milestone 7: nothing stops at the limit yet.
            "enforced": False,
        },
    }


def _progress_fields(item: NetworkProgress, view: DownloadView) -> Json:
    running = view.record.state in RUNNING_STATES and not view.in_terminal
    return {
        "id": item.id,
        "label": item.label,
        "recognised": item.recognised,
        "number": item.seat.number if item.seat else None,
        "color": item.seat.color if item.seat else None,
        "pattern": item.seat.pattern if item.seat else None,
        "name": item.name,
        "type": item.type,
        "status": item.status if running else None,
        "note": item.note,
        "speed": None if view.in_terminal else round(item.speed),
        "average_speed": round(item.average_speed),
        "bytes_used": item.bytes_used,
        "saved_bytes": item.saved_bytes,
        "extra_bytes": item.extra_bytes,
        "pieces": item.pieces,
    }


def _name(record: DownloadRecord) -> str:
    if record.final_path is not None:
        return record.final_path.name
    if record.part is not None:
        return record.part.wanted_name
    # Only a guess. The server may give another name.
    return safe_filename(None, record.request.url)


def _path(record: DownloadRecord) -> str | None:
    """Where the file is now: the finished one, or else the unfinished one."""
    if record.state is DownloadState.COMPLETED:
        return str(record.final_path)
    return str(record.part.path) if record.part else None


def download_fields(view: DownloadView) -> Json:
    record, progress = view.record, view.progress
    request = record.request
    speed = round(sum(item.speed for item in progress.networks))
    return {
        "id": record.id,
        "state": record.state,
        "in_terminal": view.in_terminal,
        "name": _name(record),
        "folder": str(request.folder),
        "path": _path(record),
        # Without the query, which can hold a token.
        "url": redact_url(request.url),
        "created_at": record.created_at,
        "completed_at": record.completed_at,
        "chosen_networks": request.networks,
        "connections": request.connections,
        "checksum": request.checksum.algorithm if request.checksum else None,
        "checksum_result": record.checksum_result,
        # Recorded a moment earlier, but until then the file has no final name.
        "sha256": record.sha256 if record.state is DownloadState.COMPLETED else None,
        "done_bytes": progress.done_bytes,
        "total_bytes": progress.total_bytes,
        "speed": None if view.in_terminal else speed,
        "verified_bytes": progress.verified_bytes,
        "networks": [_progress_fields(item, view) for item in progress.networks],
        "messages": [message.strip() for message in view.messages],
        "error": (
            None
            if record.error is None
            else error_fields(record.error_code, record.error)
        ),
    }


def map_fields(found: PieceMap) -> Json:
    """Everything about the pieces except their states, which are sent as runs."""
    return {
        "piece_count": len(found.pieces),
        "piece_size": found.piece_size,
        "fetching": [
            (item.piece, item.network, item.received) for item in found.fetching
        ],
    }


def piece_runs(pieces: Sequence[ShownPiece]) -> list[PieceRun]:
    """Neighbours that look the same become one entry. This keeps large files small."""
    runs: list[PieceRun] = []
    first = 0
    for piece, same in groupby(pieces):
        count = len(list(same))
        runs.append((first, count, piece.state.value, piece.network))
        first += count
    return runs


def changed_runs(
    old: Sequence[ShownPiece], new: Sequence[ShownPiece]
) -> list[PieceRun]:
    """Only the pieces that look different now. All, if their number changed."""
    if len(old) != len(new):
        return piece_runs(new)
    if old == new:
        return []
    runs: list[PieceRun] = []
    for index, (before, piece) in enumerate(zip(old, new, strict=True)):
        if before == piece:
            continue
        look = (piece.state.value, piece.network)
        if runs and sum(runs[-1][:2]) == index and runs[-1][2:] == look:
            first, count, *_ = runs.pop()
            runs.append((first, count + 1, *look))
        else:
            runs.append((index, 1, *look))
    return runs


def check_fields(check: NetworkCheck) -> Json:
    reply = check.reply
    return {
        "name": check.interface_name,
        "label": check.interface.identity.label,
        "type": check.network_type,
        "outcome": reply.outcome,
        "message": reply.message,
        "usable": reply.outcome in USABLE,
        "ranges": reply.outcome is Outcome.RANGES,
        "status": reply.status,
        "tries": check.tries,
        "retry_after": reply.retry_after,
        "final_url": redact_url(reply.final_url) if reply.final_url else None,
        "downgraded": reply.downgraded,
        "size": reply.file.size if reply.file else None,
    }


def link_fields(report: LinkReport) -> Json:
    warnings = [report.warning] if report.warning else []
    if report.downgraded:
        warnings.insert(0, downgrade_warning(has_checksum=False))
    files = [check.reply.file for check in report.checks if check.reply.file]
    file = files[0] if files else None
    return {
        "result": report.result,
        "explanation": report.explanation,
        "next_step": report.next_step,
        "reason": report.reason,
        "warnings": warnings,
        "url": redact_url(report.url) if report.url is not None else None,
        "file": file
        and {
            "name": file.name,
            "size": file.size,
            "content_type": file.content_type,
            "last_modified": file.last_modified,
        },
        "networks": [check_fields(check) for check in report.checks],
    }


def settings_fields(settings: Settings) -> Json:
    return {
        "folder": str(settings.folder),
        "connections": settings.connections,
        "max_running": settings.max_running,
    }
