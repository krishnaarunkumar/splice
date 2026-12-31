"""Work out what kind of network an interface is, from /sys/class/net."""

from pathlib import Path

from downloader.netif.models import NetworkType

PHONE_DRIVERS = {"rndis_host", "ipheth"}
ADAPTER_DRIVERS = {
    "asix",
    "aqc111",
    "ax88179_178a",
    "dm9601",
    "lan78xx",
    "r8152",
    "r8153_ecm",
    "smsc75xx",
    "smsc95xx",
    "sr9700",
    "sr9800",
}
# Phones and adapters both use these, so other USB details must decide.
SHARED_DRIVERS = {"cdc_ether", "cdc_ncm"}

# Makers of both phones and adapters or modems (Apple, Huawei, ZTE, Lenovo) are
# left out on purpose: their ID would not tell us which one is plugged in.
PHONE_VENDORS = {
    "04e8",  # Samsung
    "0bb4",  # HTC
    "0e8d",  # MediaTek
    "0fce",  # Sony Ericsson
    "1004",  # LG
    "18d1",  # Google
    "22b8",  # Motorola
    "22d9",  # OPPO
    "2717",  # Xiaomi
    "2a70",  # OnePlus
    "2e04",  # HMD Global (Nokia phones)
}
ADAPTER_VENDORS = {
    "0424",  # Microchip (SMSC)
    "0a46",  # Davicom
    "0b95",  # ASIX
    "0bda",  # Realtek
    "0fe6",  # ICS Advent
    "13b1",  # Linksys
    "17e9",  # DisplayLink
    "2001",  # D-Link
    "2357",  # TP-Link
}

ADB_INTERFACE = ("ff", "42", "01")
STILL_IMAGE_CLASS = "06"  # PTP, which MTP file transfer is built on
PHONE_INTERFACE_NAMES = {"MTP", "PTP", "ADB Interface"}

LOCALLY_ADMINISTERED_BIT = 0x02
MAC_SET_BY_USER = "3"


def detect_type(class_net: Path, name: str) -> NetworkType:
    """Files can vanish while we read, when a phone is unplugged."""
    interface = class_net / name
    if "virtual" in interface.resolve().parts:
        return NetworkType.VIRTUAL
    if (interface / "wireless").exists() or (interface / "phy80211").exists():
        return NetworkType.WIFI
    device = (interface / "device").resolve()
    if link_name(device / "subsystem") != "usb":
        return NetworkType.ETHERNET
    return _detect_usb_type(interface, device)


def _detect_usb_type(interface: Path, usb_interface: Path) -> NetworkType:
    driver = link_name(usb_interface / "driver")
    if driver in PHONE_DRIVERS:
        return NetworkType.USB_TETHER
    if driver in ADAPTER_DRIVERS:
        return NetworkType.ETHERNET
    if driver in SHARED_DRIVERS:
        # The parent folder is the whole USB device: the phone or the adapter.
        return _weigh_usb_signs(interface, usb_interface.parent)
    return NetworkType.USB_NETWORK


def _weigh_usb_signs(interface: Path, usb_device: Path) -> NetworkType:
    vendor = read_text(usb_device / "idVendor").lower()
    phone_interface = _has_phone_interface(usb_device)
    if vendor in ADAPTER_VENDORS:
        # An adapter has a factory MAC address. A made-up one contradicts the
        # vendor ID, but is too common elsewhere to prove a phone by itself.
        if phone_interface or _has_made_up_mac(interface):
            return NetworkType.USB_NETWORK
        return NetworkType.ETHERNET
    if phone_interface or vendor in PHONE_VENDORS:
        return NetworkType.USB_TETHER
    return NetworkType.USB_NETWORK


def _has_phone_interface(usb_device: Path) -> bool:
    return any(_is_phone_interface(path) for path in usb_device.glob("*:*"))


def _is_phone_interface(usb_interface: Path) -> bool:
    interface_class = read_text(usb_interface / "bInterfaceClass")
    description = (
        interface_class,
        read_text(usb_interface / "bInterfaceSubClass"),
        read_text(usb_interface / "bInterfaceProtocol"),
    )
    return (
        description == ADB_INTERFACE
        or interface_class == STILL_IMAGE_CLASS
        or read_text(usb_interface / "interface") in PHONE_INTERFACE_NAMES
    )


def _has_made_up_mac(interface: Path) -> bool:
    # Privacy tools may replace an adapter's MAC, which says nothing about it.
    if read_text(interface / "addr_assign_type") == MAC_SET_BY_USER:
        return False
    try:
        first_byte = int(read_text(interface / "address")[:2], 16)
    except ValueError:
        return False
    return bool(first_byte & LOCALLY_ADMINISTERED_BIT)


def link_name(link: Path) -> str:
    return link.resolve().name if link.exists() else ""


def read_text(path: Path) -> str:
    try:
        return path.read_text(errors="replace").strip()
    except OSError:
        return ""
