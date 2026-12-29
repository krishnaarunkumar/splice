"""Fail a test that leaves a task running or an asyncio error behind."""

import asyncio
import gc
import logging
from collections.abc import AsyncIterator, Iterator

import pytest


class _Records(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.ERROR)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


@pytest.fixture(autouse=True)
def no_asyncio_errors() -> Iterator[None]:
    """asyncio only logs lost task exceptions, so turn those logs into failures."""
    records = _Records()
    logger = logging.getLogger("asyncio")
    logger.addHandler(records)
    try:
        yield
        # Leaked sockets and tasks are reported only when they are collected.
        gc.collect()
    finally:
        logger.removeHandler(records)
    assert not records.messages, "\n".join(records.messages)


@pytest.fixture(autouse=True)
async def no_leftover_tasks(no_asyncio_errors: None) -> AsyncIterator[None]:
    yield
    leftover = asyncio.all_tasks() - {asyncio.current_task()}
    for task in leftover:
        task.cancel()
    await asyncio.gather(*leftover, return_exceptions=True)
    assert not leftover, f"tasks still running after the test: {leftover}"
