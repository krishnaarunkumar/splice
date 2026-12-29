"""A helper for work that must not be left half done."""

import asyncio


async def finish_first[T](task: asyncio.Task[T]) -> T:
    """Wait for a task, even if we are cancelled; then pass the cancellation on.

    A running thread cannot be stopped. Without this, a cancelled worker could
    leave a thread behind that still writes to a file we are about to close.
    """
    cancelled: asyncio.CancelledError | None = None
    while not task.done():
        try:
            # Unlike `await task`, this does not cancel the task with us.
            await asyncio.wait({task})
        except asyncio.CancelledError as error:
            cancelled = error
    if cancelled is not None:
        if not task.cancelled():
            # Reading it stops asyncio from reporting it as forgotten.
            task.exception()
        raise cancelled
    return task.result()
