"""Every error of the API in one format: a code, a message and a next step."""

import sys
import traceback
from enum import StrEnum
from http import HTTPStatus

from aiohttp import web
from aiohttp.typedefs import Handler

from downloader.engine.models import DownloadError, ErrorCode
from downloader.engine.states import InvalidStateChangeError
from downloader.netif.source import SystemCommandError, UnsupportedKernelError


class RequestErrorCode(StrEnum):
    """What is wrong with a request itself. ErrorCode has the codes of the engine."""

    INVALID_INPUT = "invalid_input"
    NOT_LOGGED_IN = "not_logged_in"
    WRONG_HOST = "wrong_host"
    WRONG_ORIGIN = "wrong_origin"
    UNKNOWN_ADDRESS = "unknown_address"
    WRONG_METHOD = "wrong_method"
    TOO_LARGE = "too_large"
    TOO_MANY_COOKIES = "too_many_cookies"
    NOT_JSON = "not_json"
    WRONG_STATE = "wrong_state"
    REFUSED = "refused"


# The next step for the user of the dashboard. The commands have theirs in hints.py.
_RESTART = "Start again from zero. This deletes the unfinished file."
_ACTIONS: dict[ErrorCode, str] = {
    ErrorCode.DATABASE: "Check that the disk is not full, and start Splice again.",
    ErrorCode.STOPPING: "Start Splice again.",
    ErrorCode.IN_USE: "Pause it in its terminal first, with Ctrl+C.",
    ErrorCode.ALREADY_RUNNING: "Pause it first if you want to change it.",
    ErrorCode.MUST_PAUSE: "Pause the download first.",
    ErrorCode.ALREADY_COMPLETE: "Start a new download to get the file again.",
    ErrorCode.ALREADY_CANCELLED: "Retry it, or remove it from the list.",
    ErrorCode.RECORD_IS_OLD: "Resume it. This only corrects the list.",
    ErrorCode.USE_RESUME: "Resume it instead.",
    ErrorCode.USE_RETRY: "Retry it instead.",
    ErrorCode.MUST_CANCEL: "Cancel it first. This deletes the unfinished file.",
    ErrorCode.NOTHING_TO_CONTINUE: "Start a new download with the new link.",
    ErrorCode.DOWNLOAD_FAILED: "Check your networks and retry it.",
    ErrorCode.NOT_CONNECTED: "Connect this network, or choose others.",
    ErrorCode.LINK_REFUSED: "Check the link, or replace it with a new one.",
    ErrorCode.NEW_LINK_REFUSED: "Look for a link to exactly the same file.",
    ErrorCode.FILE_CHANGED: _RESTART,
    ErrorCode.STORAGE: "Check the folder and the free space, and try again.",
    ErrorCode.WRONG_CHECKSUM: f"Check the checksum. {_RESTART}",
    ErrorCode.CANNOT_CONTINUE: _RESTART,
    ErrorCode.PART_MAY_BE_ANOTHER: (
        "If you are sure that it is the same file, continue with it. "
        "Otherwise start again from zero."
    ),
}
# Everything else that the engine refuses is a conflict with the state of things.
_STATUSES = {
    ErrorCode.NOT_FOUND: HTTPStatus.NOT_FOUND,
    ErrorCode.UNEXPECTED: HTTPStatus.INTERNAL_SERVER_ERROR,
    ErrorCode.DATABASE: HTTPStatus.INTERNAL_SERVER_ERROR,
    ErrorCode.SYSTEM: HTTPStatus.INTERNAL_SERVER_ERROR,
    ErrorCode.STOPPING: HTTPStatus.SERVICE_UNAVAILABLE,
}


class RequestError(Exception):
    """The request is refused before it reaches the engine."""

    def __init__(
        self,
        status: HTTPStatus,
        code: RequestErrorCode,
        message: str,
        action: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.action = action


def invalid(message: str) -> RequestError:
    return RequestError(
        HTTPStatus.BAD_REQUEST,
        RequestErrorCode.INVALID_INPUT,
        message,
        "Correct this value and try again.",
    )


def error_fields(
    code: StrEnum | None, message: str, action: str | None = None
) -> dict[str, str | None]:
    """An error as the dashboard gets it, also inside a failed download."""
    if action is None and isinstance(code, ErrorCode):
        action = _ACTIONS.get(code)
    return {
        "code": None if code is None else code.value,
        "message": message,
        "action": action,
    }


def _reply(
    status: int, code: StrEnum, message: str, action: str | None = None
) -> web.Response:
    return web.json_response(
        {"error": error_fields(code, message, action)}, status=status
    )


def _of_aiohttp(error: web.HTTPException) -> web.Response:
    """Its own replies are plain text."""
    match error.status:
        case HTTPStatus.NOT_FOUND:
            code, text = RequestErrorCode.UNKNOWN_ADDRESS, "There is nothing here."
        case HTTPStatus.METHOD_NOT_ALLOWED:
            code, text = RequestErrorCode.WRONG_METHOD, "This cannot be done here."
        case HTTPStatus.REQUEST_ENTITY_TOO_LARGE:
            code, text = RequestErrorCode.TOO_LARGE, "The request is too large."
        case _:
            code, text = RequestErrorCode.REFUSED, "The request was refused."
    reply = _reply(error.status, code, text)
    if allowed := error.headers.get("Allow"):
        reply.headers["Allow"] = allowed
    return reply


def _unexpected(request: web.Request, error: Exception) -> web.Response:
    """A mistake in Splice. Show where, but not the text: it could hold an address."""
    route = request.match_info.route.resource
    where = route.canonical if route else "an unknown address"
    print(
        f"splice: unexpected {type(error).__name__} in {request.method} {where}\n"
        + "".join(traceback.format_tb(error.__traceback__)),
        file=sys.stderr,
    )
    return _reply(
        HTTPStatus.INTERNAL_SERVER_ERROR,
        ErrorCode.UNEXPECTED,
        f"Unexpected error: {type(error).__name__}.",
        "The terminal that runs Splice shows where it happened.",
    )


@web.middleware
async def errors_as_json(request: web.Request, handler: Handler) -> web.StreamResponse:
    """The outermost layer, so that no error leaves in another format."""
    try:
        return await handler(request)
    except RequestError as error:
        return _reply(error.status, error.code, str(error), error.action)
    except DownloadError as error:
        status = _STATUSES.get(error.code, HTTPStatus.CONFLICT)
        return _reply(status, error.code, str(error))
    except InvalidStateChangeError as error:
        # A terminal changed the download at the same moment.
        return _reply(
            HTTPStatus.CONFLICT,
            RequestErrorCode.WRONG_STATE,
            str(error),
            "Look at its new state and try again.",
        )
    except (SystemCommandError, UnsupportedKernelError) as error:
        return _reply(HTTPStatus.INTERNAL_SERVER_ERROR, ErrorCode.SYSTEM, str(error))
    except web.HTTPException as error:
        return _of_aiohttp(error)
    except web.RequestPayloadError:
        return _reply(
            HTTPStatus.BAD_REQUEST,
            RequestErrorCode.INVALID_INPUT,
            "The body of the request is broken.",
        )
    except ConnectionError:
        # The browser left. There is nobody to answer.
        raise
    except Exception as error:
        return _unexpected(request, error)
