"""Read which Wi-Fi an interface is connected to."""

import re
from collections.abc import Sequence

from downloader.netif.commands_linux import run_command
from downloader.netif.source import SystemCommandError

_SSID_LINE = re.compile(r"^\s*SSID: (.+)$", re.MULTILINE)
_ESCAPED = re.compile(rb"\\x([0-9a-f]{2})")


def _text(ssid: bytes) -> str:
    """A Wi-Fi name can be any bytes. Different ones must stay different."""
    return ssid.decode(errors="backslashreplace")


def parse_iw(output: str) -> str | None:
    """`iw` writes special characters as \\x and two digits."""
    match = _SSID_LINE.search(output)
    if match is None:
        return None
    return _text(
        _ESCAPED.sub(lambda found: bytes.fromhex(found[1].decode()), match[1].encode())
    )


def parse_nmcli(output: str) -> str | None:
    for line in output.splitlines():
        active, _, digits = line.partition(":")
        if active == "yes" and digits:
            try:
                return _text(bytes.fromhex(digits))
            except ValueError:
                return None
    return None


async def read_ssid(name: str) -> str | None:
    """None if it is not connected or nobody can tell us."""
    try:
        return parse_iw(await run_command("iw", "dev", name, "link"))
    except SystemCommandError:
        pass
    try:
        # The digits need no escaping, unlike the name itself.
        return parse_nmcli(
            await run_command(
                "nmcli", "-t", "-f", "ACTIVE,SSID-HEX",
                "device", "wifi", "list", "ifname", name, "--rescan", "no",
            )
        )  # fmt: skip
    except SystemCommandError:
        return None


class WifiNames:
    """Remembers the last name, for the moments in which none can be read.

    While Wi-Fi changes to another access point it is not connected, but it is still
    the same network. No data can flow then, so nothing is counted wrongly.
    """

    def __init__(self) -> None:
        self._last: dict[str, str] = {}

    async def read(self, interfaces: Sequence[str]) -> dict[str, str]:
        found = {}
        for name in interfaces:
            ssid = await read_ssid(name) or self._last.get(name)
            if ssid is not None:
                found[name] = ssid
        # An interface that disappeared may come back in another place.
        self._last = found
        return dict(found)
