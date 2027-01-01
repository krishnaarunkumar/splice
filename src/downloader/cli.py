"""The `splice` command."""

import argparse
from collections.abc import Sequence
from enum import StrEnum
from pathlib import Path

from downloader import __version__
from downloader.api.add import AddRequest, run_add
from downloader.api.command import DEFAULT_PORT, run_login, run_logout, run_serve
from downloader.engine.command import run_get
from downloader.engine.local_linux import linux_system
from downloader.engine.manage import (
    run_cancel,
    run_continue,
    run_list,
    run_remove,
    run_remove_finished,
)
from downloader.engine.models import MOST_CONNECTIONS, Checksum, DownloadRequest
from downloader.engine.replace import run_replace_link
from downloader.engine.storage import parse_checksum
from downloader.netif.command import run_networks
from downloader.netif.platform_linux import linux_platform
from downloader.netif.reachability import DEFAULT_CHECK_URL
from downloader.probe.command import run_check
from downloader.store.database import default_state_folder


class Command(StrEnum):
    ADD = "add"
    CANCEL = "cancel"
    CHECK = "check"
    GET = "get"
    LIST = "list"
    LOGIN = "login"
    LOGOUT = "logout"
    NETWORKS = "networks"
    REMOVE = "remove"
    REPLACE_LINK = "replace-link"
    RESUME = "resume"
    RETRY = "retry"
    SERVE = "serve"
    VERSION = "version"


def _connections(text: str) -> int:
    number = int(text)
    if not 1 <= number <= MOST_CONNECTIONS:
        raise argparse.ArgumentTypeError(f"use a number from 1 to {MOST_CONNECTIONS}")
    return number


def _port(text: str) -> int:
    number = int(text)
    # Lower ones need root.
    if not 1024 <= number <= 65535:
        raise argparse.ArgumentTypeError("use a number from 1024 to 65535")
    return number


def _network_names(text: str) -> tuple[str, ...]:
    names = tuple(dict.fromkeys(name.strip() for name in text.split(",")))
    if not all(names):
        raise argparse.ArgumentTypeError("give names such as wlan0,usb0")
    return names


def _new_networks(text: str) -> tuple[str, ...]:
    """Like _network_names, and "all" goes back to every network."""
    return () if text.strip() == "all" else _network_names(text)


def _checksum(text: str) -> Checksum:
    try:
        return parse_checksum(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def _add_get(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    get = subparsers.add_parser(
        Command.GET, help="download a file over every network at once"
    )
    get.add_argument("url", help="an http or https link to a file")
    get.add_argument(
        "--folder",
        type=Path,
        default=Path(),
        help="where to save the file (default: the current folder)",
    )
    get.add_argument(
        "--networks",
        type=_network_names,
        metavar="NAMES",
        help="use only these, such as wlan0,usb0 (default: all networks)",
    )
    get.add_argument(
        "--connections",
        type=_connections,
        default=2,
        metavar="N",
        help="connections for each network (default: %(default)s)",
    )
    get.add_argument(
        "--checksum",
        type=_checksum,
        metavar="SUM",
        help="verify the file: sha256:<hex>, sha512:, sha1: or md5:",
    )
    get.add_argument(
        "--include-virtual",
        action="store_true",
        help="also use virtual interfaces, such as those in the test lab",
    )


def _add_add(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    add = subparsers.add_parser(
        Command.ADD, help="give a download to the running server, and watch it there"
    )
    add.add_argument("url", help="an http or https link to a file")
    add.add_argument(
        "--folder",
        type=Path,
        help="where to save the file (default: the folder in the settings)",
    )
    add.add_argument(
        "--networks",
        type=_network_names,
        metavar="NAMES",
        help="use only these, such as wlan0,usb0 (default: all networks)",
    )
    add.add_argument(
        "--checksum",
        type=_checksum,
        metavar="SUM",
        help="verify the file: sha256:<hex>, sha512:, sha1: or md5:",
    )


def _add_remove(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    remove = subparsers.add_parser(
        Command.REMOVE,
        help="remove downloads from the list; downloaded files are kept",
    )
    which = remove.add_mutually_exclusive_group(required=True)
    which.add_argument("id", type=int, nargs="?", help="the number from `splice list`")
    which.add_argument(
        "--finished",
        action="store_true",
        help="remove every completed and cancelled download; asks first",
    )
    remove.add_argument(
        "--yes", action="store_true", help="do not ask (for scripts, with --finished)"
    )


def _add_yes(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--yes",
        action="store_true",
        help="do not ask before deleting the unfinished file (for scripts)",
    )


def _add_continue(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
    command: Command,
    text: str,
) -> None:
    parser = subparsers.add_parser(command, help=text)
    parser.add_argument("id", type=int, help="the number from `splice list`")
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument(
        "--same-file",
        action="store_true",
        help="the unfinished file is the right one, although its inode changed",
    )
    choice.add_argument(
        "--restart",
        action="store_true",
        help="delete the unfinished file and start from zero",
    )
    _add_yes(parser)
    parser.add_argument(
        "--networks",
        type=_new_networks,
        metavar="NAMES",
        help='use only these from now on, or "all" (default: as chosen before)',
    )
    parser.add_argument(
        "--include-virtual",
        action="store_true",
        help="also use virtual interfaces, such as those in the test lab",
    )


def _add_serve(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    serve = subparsers.add_parser(
        Command.SERVE, help="start the server for the dashboard, on this computer only"
    )
    serve.add_argument(
        "--port",
        type=_port,
        default=DEFAULT_PORT,
        metavar="N",
        help="listen on this port of 127.0.0.1 (default: %(default)s)",
    )
    serve.add_argument(
        "--no-browser", action="store_true", help="do not open the page in a browser"
    )
    serve.add_argument(
        "--include-virtual",
        action="store_true",
        help="also use virtual interfaces, such as those in the test lab",
    )
    subparsers.add_parser(
        Command.LOGIN, help="print a new login link for the running server"
    )
    subparsers.add_parser(
        Command.LOGOUT, help="log out every browser; downloads are not affected"
    )


def _add_manage(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    subparsers.add_parser(Command.LIST, help="show every download and its state")
    _add_continue(subparsers, Command.RESUME, "continue a paused download")
    _add_continue(subparsers, Command.RETRY, "try a failed or cancelled one again")
    _add_remove(subparsers)
    link = subparsers.add_parser(
        Command.REPLACE_LINK, help="give a download a new link to the same file"
    )
    link.add_argument("id", type=int, help="the number from `splice list`")
    link.add_argument("url", help="the new http or https link")
    link.add_argument(
        "--include-virtual",
        action="store_true",
        help="also use virtual interfaces, such as those in the test lab",
    )
    cancel = subparsers.add_parser(
        Command.CANCEL, help="give up a download and delete its unfinished file"
    )
    cancel.add_argument("id", type=int, help="the number from `splice list`")
    _add_yes(cancel)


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
    check = subparsers.add_parser(
        Command.CHECK, help="test a download link on every network"
    )
    check.add_argument("url", help="an http or https link to a file")
    check.add_argument(
        "--include-virtual",
        action="store_true",
        help="also use virtual interfaces, such as those in the test lab",
    )
    _add_get(subparsers)
    _add_add(subparsers)
    _add_manage(subparsers)
    _add_serve(subparsers)
    subparsers.add_parser(Command.VERSION, help="print the version")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    local = linux_system(default_state_folder())
    match Command(args.command):
        case Command.ADD:
            return run_add(
                local,
                AddRequest(args.url, args.folder, args.networks, args.checksum),
            )
        case Command.CHECK:
            platform = linux_platform(include_virtual=args.include_virtual)
            return run_check(platform, args.url)
        case Command.GET:
            platform = linux_platform(include_virtual=args.include_virtual)
            request = DownloadRequest(
                args.url, args.folder, args.networks, args.connections, args.checksum
            )
            return run_get(platform, local, request)
        case Command.LIST:
            return run_list(local)
        case Command.RESUME | Command.RETRY:
            return run_continue(
                linux_platform(include_virtual=args.include_virtual),
                local,
                args.id,
                retry=args.command == Command.RETRY,
                same_file=args.same_file,
                restart=args.restart,
                yes=args.yes,
                networks=args.networks,
            )
        case Command.REMOVE:
            if args.finished:
                return run_remove_finished(local, yes=args.yes)
            return run_remove(local, args.id)
        case Command.REPLACE_LINK:
            platform = linux_platform(include_virtual=args.include_virtual)
            return run_replace_link(platform, local, args.id, args.url)
        case Command.CANCEL:
            return run_cancel(local, args.id, yes=args.yes)
        case Command.NETWORKS:
            platform = linux_platform(include_virtual=args.include_virtual)
            return run_networks(platform, args.check_url, watch=args.watch)
        case Command.VERSION:
            print(__version__)
            return 0
        case Command.SERVE:
            platform = linux_platform(include_virtual=args.include_virtual)
            return run_serve(platform, local, args.port, browser=not args.no_browser)
        case Command.LOGIN:
            return run_login(local)
        case Command.LOGOUT:
            return run_logout(local)
