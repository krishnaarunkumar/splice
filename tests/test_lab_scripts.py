"""The lab's own scripts, tested without starting a lab."""

import socket
import struct
import subprocess
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from dns_server import build_answer
from file_server import PathOnlyLogger

LAB = Path(__file__).parent.parent / "scripts" / "lab"


def question(name: str, record_type: int = 1) -> bytes:
    labels = b"".join(bytes([len(part)]) + part.encode() for part in name.split("."))
    header = struct.pack("!HHHHHH", 7, 0x0100, 1, 0, 0, 0)
    return header + labels + b"\0" + struct.pack("!HH", record_type, 1)


def test_blocked_namespaces_only_print_the_options(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = tmp_path / "calls"
    blocked = tmp_path / "unshare"
    blocked.write_text(
        f'#!/bin/sh\necho "$@" >>{calls}\n'
        'echo "unshare failed: Operation not permitted" >&2\nexit 1\n'
    )
    blocked.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")

    result = subprocess.run(
        [LAB / "lab.sh", "run", "touch", tmp_path / "started"],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 1
    assert "Operation not permitted" in result.stderr
    assert "Nothing was changed. Your options:" in result.stderr
    # Only the harmless probe ran: no second start, and never the command.
    assert len(calls.read_text().splitlines()) == 1
    assert not (tmp_path / "started").exists()


def test_inside_script_refuses_to_run_directly() -> None:
    result = subprocess.run(
        ["bash", LAB / "inside.sh", "true"], capture_output=True, text=True
    )
    assert result.returncode == 1
    assert "must be started by lab.sh" in result.stderr


def test_access_log_has_no_query_string(capsys: pytest.CaptureFixture[str]) -> None:
    request = make_mocked_request("GET", "/files/a.bin?token=secret")
    PathOnlyLogger.__new__(PathOnlyLogger).log(request, web.Response(status=206), 0.1)
    output = capsys.readouterr().out
    assert "/files/a.bin - 206" in output
    assert "secret" not in output


def test_dns_answers() -> None:
    known = build_answer(question("files.lab.test"), "files.lab.test", "203.0.113.10")
    assert known.endswith(socket.inet_aton("203.0.113.10"))
    unknown = build_answer(question("other.test"), "files.lab.test", "203.0.113.10")
    assert unknown[3] & 0x0F == 3
    ipv6 = build_answer(question("files.lab.test", 28), "files.lab.test", "192.0.2.1")
    assert struct.unpack_from("!HHHH", ipv6)[3] == 0
