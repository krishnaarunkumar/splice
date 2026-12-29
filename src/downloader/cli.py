"""The `splice` command."""

import argparse
import sys
from collections.abc import Sequence
from enum import StrEnum

from downloader import __version__
from downloader.netif.command import run_networks
from downloader.netif.platform_linux import linux_platform
from downloader.netif.reachability import DEFAULT_CHECK_URL


class Command(StrEnum):
    NETWORKS = "networks"
    SERVE = "serve"
    VERSION = "version"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="splice",
        description="Download one file over every internet connection at once.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    networks = subparsers.add_parser(
        Command.NETWORKS, help="list the networks that can be used"
    )
    networks.add_argument(
        "--watch", action="store_true", help="keep running and show every change"
    )
    networks.add_argument(
        "--check-url",
        default=DEFAULT_CHECK_URL,
        metavar="URL",
        help="address that answers HTTP 204 when the internet works "
        "(default: %(default)s)",
    )
    networks.add_argument(
        "--include-virtual",
        action="store_true",
        help="also list virtual interfaces, such as those in the test lab",
    )
    subparsers.add_parser(Command.SERVE, help="start the dashboard (not built yet)")
    subparsers.add_parser(Command.VERSION, help="print the version")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    match Command(args.command):
        case Command.NETWORKS:
            platform = linux_platform(include_virtual=args.include_virtual)
            return run_networks(platform, args.check_url, watch=args.watch)
        case Command.VERSION:
            print(__version__)
            return 0
        case Command.SERVE:
            # Failing is deliberate: pretending to serve would be fake behaviour.
            print("The dashboard server is not built yet.", file=sys.stderr)
            return 1
