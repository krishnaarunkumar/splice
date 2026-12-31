"""Read what the browser sends. Nothing here trusts it."""

import asyncio
import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NoReturn

from aiohttp import web

from downloader.api.errors import invalid
from downloader.engine.models import MOST_CONNECTIONS, Checksum
from downloader.engine.storage import parse_checksum
from downloader.probe.headers import is_web_address

# JavaScript cannot count further than this without errors.
LARGEST_NUMBER = 2**53 - 1
_LONGEST_URL = 8000
_LONGEST_PATH = 4000
_LONGEST_NAME = 64
_MOST_NAMES = 64
_LONGEST_CHECKSUM = 200


def _no_constant(name: str) -> NoReturn:
    raise ValueError(f"{name} is no JSON")


async def read_fields(request: web.Request, *allowed: str) -> Fields:
    """A JSON object with only these names. No body counts as an empty object."""
    body = await request.read()
    if not body:
        return Fields({})
    try:
        # NaN and Infinity are not JSON, but Python would accept them.
        values = json.loads(body, parse_constant=_no_constant)
    except ValueError, RecursionError:
        raise invalid("The body is not valid JSON.") from None
    if not isinstance(values, dict):
        raise invalid("The body has to be a JSON object.")
    # A mistyped name would otherwise be ignored without a word.
    if unknown := values.keys() - set(allowed):
        raise invalid(f"Unknown field: {min(unknown)[:_LONGEST_NAME]!r}.")
    return Fields(values)


class Fields:
    """Each method gives a checked value, or raises an error that names the field."""

    def __init__(self, values: Mapping[str, Any]) -> None:
        self._values = values

    def __contains__(self, name: str) -> bool:
        return name in self._values

    def is_null(self, name: str) -> bool:
        return self._values.get(name) is None

    def flag(self, name: str) -> bool:
        value = self._values.get(name, False)
        if not isinstance(value, bool):
            raise invalid(f"{name}: use true or false.")
        return value

    def number(self, name: str, most: int) -> int:
        value = self._values.get(name)
        # In Python, True is an int too.
        if type(value) is not int or not 1 <= value <= most:
            raise invalid(f"{name}: use a whole number from 1 to {most}.")
        return value

    def text(self, name: str, longest: int) -> str:
        value = self._values.get(name)
        if not isinstance(value, str) or not value.strip():
            raise invalid(f"{name}: give a text.")
        if len(value) > longest:
            raise invalid(f"{name}: this is too long.")
        return value

    def url(self) -> str:
        """A link that could be downloaded. Whether it works is another question."""
        url = self.any_url()
        if not is_web_address(url):
            raise invalid(
                "url: give a full http:// or https:// link without a user name or "
                "password."
            )
        return url

    def any_url(self) -> str:
        return self.text("url", _LONGEST_URL).strip()

    def connections(self) -> int:
        return self.number("connections", MOST_CONNECTIONS)

    def networks(self) -> tuple[str, ...] | None:
        """Interface names, such as wlan0. None means every network."""
        value = self._values.get("networks")
        if value is None:
            return None
        if (
            not isinstance(value, list)
            or not 1 <= len(value) <= _MOST_NAMES
            or not all(_is_name(name) for name in value)
        ):
            raise invalid('networks: give a list such as ["wlan0", "usb0"], or null.')
        return tuple(dict.fromkeys(value))

    def checksum(self) -> Checksum | None:
        if self._values.get("checksum") is None:
            return None
        try:
            return parse_checksum(self.text("checksum", _LONGEST_CHECKSUM))
        except ValueError as error:
            raise invalid(f"checksum: {error}.") from None

    async def folder(self) -> Path:
        """A folder that exists. The file name in it is never chosen by a request."""
        text = self.text("folder", _LONGEST_PATH)
        path = Path(text)
        if "\0" in text or not path.is_absolute() or ".." in path.parts:
            raise invalid("folder: give a full path, without '..'.")
        try:
            os.fsencode(text)
            exists = await asyncio.to_thread(path.is_dir)
        except OSError, ValueError:
            exists = False
        if not exists:
            raise invalid("folder: this folder does not exist.")
        return path


def _is_name(value: object) -> bool:
    return (
        isinstance(value, str)
        and 1 <= len(value) <= _LONGEST_NAME
        and value.isprintable()
        and " " not in value
    )


def query_number(request: web.Request, name: str, most: int) -> int | None:
    text = request.query.get(name)
    if text is None:
        return None
    # isdecimal() alone would also accept digits of other scripts.
    if text.isascii() and text.isdecimal() and len(text) <= len(str(most)):
        number = int(text)
        if 1 <= number <= most:
            return number
    raise invalid(f"{name}: use a whole number from 1 to {most}.")
