"""Recognise a phone or an adapter again, although its interface name changed.

A phone gets another name on another USB port, and its MAC address is made up. Its
serial number stays the same.
"""

import hashlib
from pathlib import Path

from downloader.netif.interface_type_linux import read_text
from downloader.netif.models import NetworkIdentity, NetworkType
from downloader.probe.headers import clean

# Many cheap devices have the same placeholder instead of a serial number.
_DUMMY_WORDS = {"unknown", "none", "null", "default", "android", "serialnumber"}
_COUNTING = ("0123456789" * 3, "0123456789abcdef" * 3)
_PERMANENT_MAC = "0"


def is_dummy_serial(serial: str) -> bool:
    """True for 0123456789ABCDEF, 000000, 12345678 and similar ones."""
    text = "".join(character for character in serial.lower() if character.isalnum())
    # "000001" is as common as "1".
    digits = text.lstrip("0")
    return (
        len(set(digits)) <= 1
        or text in _DUMMY_WORDS
        or any(digits in counting for counting in _COUNTING)
    )


def _hashed(kind: str, *parts: str) -> str:
    """Such numbers identify a person's device, so do not store them readably."""
    digest = hashlib.sha256("\n".join(parts).lower().encode()).hexdigest()
    return f"{kind}:{digest[:32]}"


def wifi_identity(ssid: str) -> NetworkIdentity:
    return NetworkIdentity(f"wifi:{ssid}", clean(ssid))


def device_identity(
    class_net: Path, name: str, network_type: NetworkType
) -> NetworkIdentity | None:
    """None if nothing about the device is reliable. Blocks for a moment."""
    interface = class_net / name
    match network_type:
        case NetworkType.USB_TETHER | NetworkType.USB_NETWORK:
            return _usb_identity((interface / "device").resolve().parent)
        case NetworkType.ETHERNET:
            return _adapter_identity(interface, name)
        case _:
            return None


def _usb_identity(usb_device: Path) -> NetworkIdentity | None:
    vendor = read_text(usb_device / "idVendor")
    serial = read_text(usb_device / "serial")
    if not vendor or is_dummy_serial(serial):
        return None
    # The product ID is left out: phones change it with the USB mode.
    label = clean(read_text(usb_device / "product")) or "USB device"
    return NetworkIdentity(_hashed("usb", vendor, serial), label)


def _adapter_identity(interface: Path, name: str) -> NetworkIdentity | None:
    address = read_text(interface / "address")
    # Privacy tools and some drivers make one up, and then it changes.
    if not address or read_text(interface / "addr_assign_type") != _PERMANENT_MAC:
        return None
    return NetworkIdentity(_hashed("mac", address), f"Ethernet {name}")
