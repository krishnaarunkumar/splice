"""The next step for each error, as commands. The dashboard has its own texts."""

from downloader.engine.models import DownloadError, ErrorCode

_RESTART = "To start again from zero: `splice resume {id} --restart`."
_HINTS = {
    ErrorCode.IN_USE: "Pause it there first. In a terminal, Ctrl+C does that.",
    ErrorCode.RECORD_IS_OLD: "`splice resume {id}` corrects the record.",
    ErrorCode.USE_RESUME: "Use `splice resume {id}`.",
    ErrorCode.USE_RETRY: "Use `splice retry {id}`.",
    ErrorCode.MUST_CANCEL: "Use `splice cancel {id}` first.",
    ErrorCode.NOTHING_TO_CONTINUE: "Use `splice get` with the new link.",
    ErrorCode.NOT_CONNECTED: "Run `splice networks` to see the names.",
    ErrorCode.CANNOT_CONTINUE: _RESTART,
    ErrorCode.PART_MAY_BE_ANOTHER: (
        "If you are sure that it is the same file: `splice resume {id} --same-file`. "
        + _RESTART
    ),
}


def with_hint(error: DownloadError, download_id: int | None) -> str:
    hint = _HINTS.get(error.code)
    if hint is None or (download_id is None and "{id}" in hint):
        return str(error)
    return f"{error} {hint.format(id=download_id)}"
