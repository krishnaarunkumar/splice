import pytest

from downloader.probe.headers import (
    parse_first_byte_range,
    redact_url,
    safe_filename,
)

URL = "http://example.com/files/from%20url.iso?token=secret"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("bytes 0-0/1", (True, 1)),
        ("bytes 0-0/*", (True, None)),
        ("bytes 0-0/0", (False, None)),
        ("bytes 1-1/10", (False, None)),
        ("bytes 0-0/10, bytes 0-0/10", (False, None)),
        ("bytes 0-0/-5", (False, None)),
        ("bytes */10", (False, None)),
        ("0-0/10", (False, None)),
    ],
)
def test_content_range(value: str, expected: tuple[bool, int | None]) -> None:
    assert parse_first_byte_range(value) == expected


@pytest.mark.parametrize(
    ("disposition", "expected"),
    [
        (None, "from url.iso"),
        ('attachment; filename="a.zip"', "a.zip"),
        ("attachment; filename*=UTF-8''r%C3%A9sum%C3%A9.pdf", "résumé.pdf"),
        ('attachment; filename="../../.bashrc"', "bashrc"),
        ('attachment; filename="..\\..\\evil.exe"', "evil.exe"),
        ('attachment; filename="a\x1b[2J\u202egpj.exe"', "a[2Jgpj.exe"),
        ('attachment; filename=".."', "from url.iso"),
        ("complete nonsense;;;", "from url.iso"),
    ],
)
def test_safe_filename(disposition: str | None, expected: str) -> None:
    assert safe_filename(disposition, URL) == expected


def test_filename_has_a_default() -> None:
    assert safe_filename(None, "http://example.com/") == "download"


def test_long_filename_is_cut_but_keeps_its_ending() -> None:
    name = safe_filename(f'attachment; filename="{"é" * 300}.iso"', URL)
    assert len(name.encode()) <= 255
    assert name.endswith("é.iso")


def test_shown_address_hides_secrets() -> None:
    url = "https://user:pw@example.com:8443/a?token=secret#part"
    assert redact_url(url) == "https://example.com:8443/a?..."
