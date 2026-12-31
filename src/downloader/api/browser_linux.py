"""Open a page in the user's browser."""

import asyncio
import os
import webbrowser


def has_screen() -> bool:
    """Without one, Python would start a text browser in this terminal."""
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


async def open_browser(link: str) -> None:
    # If it fails, the user still has the link from the terminal.
    await asyncio.to_thread(webbrowser.open, link)
