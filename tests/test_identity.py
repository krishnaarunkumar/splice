"""Recognising the same phone, Wi-Fi or adapter again."""

from pathlib import Path

import pytest

from downloader.netif import wifi_linux
from downloader.netif.identity_linux import (
    device_identity,
    is_dummy_serial,
    wifi_identity,
)
from downloader.netif.models import NetworkInterface, NetworkType
from downloader.netif.source import SystemCommandError
from downloader.netif.wifi_linux import WifiNames, parse_iw, parse_nmcli, read_ssid

SERIAL = "ZY22ABC7K9"
USB = NetworkType.USB_TETHER


def plug_phone(
    root: Path, name: str, port: str, serial: str | None = SERIAL, product: str = "2e24"
) -> None:
    """A fake /sys/class/net entry for a phone on one USB port."""
    device = root / "devices" / port
    (device / f"{port}:1.0").mkdir(parents=True)
    (device / "idVendor").write_text("22b8\n")
    (device / "idProduct").write_text(f"{product}\n")
    (device / "product").write_text("My phone\n")
    if serial is not None:
        (device / "serial").write_text(f"{serial}\n")
    (root / name).mkdir()
    (root / name / "device").symlink_to(device / f"{port}:1.0")


def plug_adapter(root: Path, name: str, mac: str, origin: str = "0") -> None:
    (root / name).mkdir()
    (root / name / "address").write_text(f"{mac}\n")
    (root / name / "addr_assign_type").write_text(f"{origin}\n")


def test_phone_is_the_same_on_another_port_and_in_another_mode(tmp_path: Path) -> None:
    plug_phone(tmp_path, "enp5s0u1", "3-1")
    plug_phone(tmp_path, "enp5s0u2", "3-2", product="2e25")
    plug_phone(tmp_path, "enp5s0u3", "3-3", serial="ZY22ABC7K8")
    first, moved, other = (
        device_identity(tmp_path, name, USB)
        for name in ("enp5s0u1", "enp5s0u2", "enp5s0u3")
    )
    assert first is not None
    assert first == moved != other
    assert first.recognised
    assert first.label == "My phone"
    assert SERIAL.lower() not in first.key.lower()


@pytest.mark.parametrize(
    "serial",
    [
        "0123456789ABCDEF", "0123456789abcdef", "123456789ABCDEF", "0123456789",
        "1234567890", "12345678", "00000000", "000001", "FFFFFFFF", "unknown", "", "1",
    ],
)  # fmt: skip
def test_dummy_serial_numbers_are_not_recognised(tmp_path: Path, serial: str) -> None:
    assert is_dummy_serial(serial)
    plug_phone(tmp_path, "usb0", "3-1", serial)
    assert device_identity(tmp_path, "usb0", USB) is None
    # Without an identity, the interface name is all that is left.
    interface = NetworkInterface("usb0", "10.0.0.2", None, USB)
    assert interface.identity.key == "name:usb0"
    assert not interface.identity.recognised


@pytest.mark.parametrize("serial", [SERIAL, "R58M12ABCDE", "9B261FFAZ0045X", "1a2b3c4"])
def test_real_serial_numbers(serial: str) -> None:
    assert not is_dummy_serial(serial)


def test_phone_without_a_serial_number(tmp_path: Path) -> None:
    plug_phone(tmp_path, "usb0", "3-1", serial=None)
    assert device_identity(tmp_path, "usb0", USB) is None


def test_adapter_is_known_by_its_permanent_address(tmp_path: Path) -> None:
    mac = "00:e0:4c:11:22:33"
    plug_adapter(tmp_path, "eth0", mac)
    plug_adapter(tmp_path, "eth7", mac)
    plug_adapter(tmp_path, "eth8", mac, origin="3")
    ethernet = NetworkType.ETHERNET
    first = device_identity(tmp_path, "eth0", ethernet)
    again = device_identity(tmp_path, "eth7", ethernet)
    assert first is not None
    assert again is not None
    assert first.key == again.key
    assert mac not in first.key
    # A made-up address will change, so it proves nothing.
    assert device_identity(tmp_path, "eth8", ethernet) is None


def test_wifi_names_of_iw() -> None:
    output = "Connected to 00:11:22:33:44:55 (on wlan0)\n\tSSID: {}\n\tfreq: 5180.0\n"
    assert parse_iw(output.format("My Home")) == "My Home"
    assert parse_iw(output.format(r"caf\xc3\xa9\x20")) == "café "
    assert parse_iw(output.format(r"a\x5cx41")) == r"a\x41"
    assert parse_iw("Not connected.\n") is None


def test_wifi_names_of_nmcli() -> None:
    assert parse_nmcli("no:4142\nyes:636166C3A9\n") == "café"
    assert parse_nmcli("no:4142\n") is None
    assert parse_nmcli("yes:zz\n") is None


def test_wifi_names_that_are_not_text_stay_different() -> None:
    first, second = parse_nmcli("yes:FF"), parse_nmcli("yes:FE")
    assert first is not None
    assert second is not None
    assert wifi_identity(first) != wifi_identity(second)


async def test_nmcli_is_asked_if_iw_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    async def run(*command: str) -> str:
        if command[0] == "iw":
            raise SystemCommandError("cannot run iw")
        return "yes:486F6D65\n"

    monkeypatch.setattr(wifi_linux, "run_command", run)
    assert await read_ssid("wlan0") == "Home"


async def test_short_interruption_does_not_change_the_wifi(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answers: list[str | None] = ["Home", None, "Cafe", None]

    async def read(_: str) -> str | None:
        return answers.pop(0)

    monkeypatch.setattr(wifi_linux, "read_ssid", read)
    names = WifiNames()
    assert [await names.read(["wlan0"]) for _ in range(3)] == [
        {"wlan0": "Home"},
        {"wlan0": "Home"},
        {"wlan0": "Cafe"},
    ]
    # Unplugged, and back without a name: do not guess.
    assert await names.read([]) == {}
    assert await names.read(["wlan0"]) == {}
