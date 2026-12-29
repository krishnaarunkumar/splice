"""The `downloader` command."""

import argparse
import sys
from collections.abc import Sequence
from enum import StrEnum

from downloader import __version__


class Command(StrEnum):
    SERVE = "serve"
    VERSION = "version"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="downloader",
        description="Download one file over every internet connection at once.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser(Command.SERVE, help="start the dashboard (not built yet)")
    subparsers.add_parser(Command.VERSION, help="print the version")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    match Command(args.command):
        case Command.VERSION:
            print(__version__)
            return 0
        case Command.SERVE:
            # Failing is deliberate: pretending to serve would be fake behaviour.
            print("The dashboard server is not built yet.", file=sys.stderr)
            return 1
