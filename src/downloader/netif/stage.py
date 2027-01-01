"""How far a request got, so that a timeout can say what did not answer."""

from dataclasses import dataclass
from enum import IntEnum
from types import SimpleNamespace

import aiohttp


class Stage(IntEnum):
    """In order: a higher stage proves that the ones before it worked."""

    NOT_STARTED = 0
    LOOKING_UP = 1
    CONNECTING = 2
    # TCP and TLS are ready. Only the server itself can be slow now.
    CONNECTED = 3


@dataclass(slots=True)
class Progress:
    """Give this to a request as `trace_request_ctx`, and the session fills it."""

    stage: Stage = Stage.NOT_STARTED


def _note(context: SimpleNamespace, stage: Stage) -> None:
    # Requests for pieces of a file do not ask for this.
    progress = context.trace_request_ctx
    if isinstance(progress, Progress):
        progress.stage = stage


def stage_tracing() -> aiohttp.TraceConfig:
    """aiohttp raises the same error for a slow lookup and a slow connection, so we
    listen to its steps instead."""

    async def looking_up(
        _: aiohttp.ClientSession,
        context: SimpleNamespace,
        __: aiohttp.TraceDnsResolveHostStartParams,
    ) -> None:
        _note(context, Stage.LOOKING_UP)

    async def looked_up(
        _: aiohttp.ClientSession,
        context: SimpleNamespace,
        __: aiohttp.TraceDnsResolveHostEndParams,
    ) -> None:
        _note(context, Stage.CONNECTING)

    async def connecting(
        _: aiohttp.ClientSession,
        context: SimpleNamespace,
        __: aiohttp.TraceConnectionCreateStartParams,
    ) -> None:
        # An address made of numbers needs no lookup.
        _note(context, Stage.CONNECTING)

    async def connected(
        _: aiohttp.ClientSession,
        context: SimpleNamespace,
        __: aiohttp.TraceConnectionCreateEndParams,
    ) -> None:
        _note(context, Stage.CONNECTED)

    tracing = aiohttp.TraceConfig()
    tracing.on_dns_resolvehost_start.append(looking_up)
    tracing.on_dns_resolvehost_end.append(looked_up)
    tracing.on_connection_create_start.append(connecting)
    tracing.on_connection_create_end.append(connected)
    return tracing
