"""Type detection on fake /sys folders."""

from pathlib import Path

import pytest

from downloader.netif.interface_type_linux import detect_type
from downloader.netif.models import NetworkType

FACTORY_MAC = "00:e0:4c:11:22:33"
MADE_UP_MAC = "02:e0:4c:11:22:33"
REALTEK = "0bda"
SAMSUNG = "04e8"
LENOVO = "17ef"
NETWORK_ONLY = ("02", "06", "00")
ADB = ("ff", "42", "01")
PTP = ("06", "01", "01")

UsbInterface = tuple[str, str, str]


class FakeSysfs:
    def __init__(self, root: Path) -> None:
        self.class_net = root / "class" / "net"
        self.class_net.mkdir(parents=True)
        self._root = root

    def add(self, device: Path, bus: str, driver: str) -> Path:
        """Create net0 on a device and return its interface folder."""
        for kind, name in (("subsystem", bus), ("driver", driver)):
            target = self._root / kind / name
            target.mkdir(parents=True)
            (device / kind).symlink_to(target)
        interface = device / "net" / "net0"
        interface.mkdir(parents=True)
        (interface / "device").symlink_to(device)
        (self.class_net / "net0").symlink_to(interface)
        return interface

    def add_usb(
        self,
        driver: str,
        vendor: str,
        *extra: UsbInterface,
        mac: str = FACTORY_MAC,
        mac_origin: str = "0",
    ) -> Path:
        usb_device = self._root / "devices" / "pci0" / "usb1" / "1-4"
        for number, codes in enumerate([NETWORK_ONLY, *extra]):
            folder = usb_device / f"1-4:1.{number}"
            folder.mkdir(parents=True)
            names = ("bInterfaceClass", "bInterfaceSubClass", "bInterfaceProtocol")
            for name, code in zip(names, codes, strict=True):
                (folder / name).write_text(f"{code}\n")
        (usb_device / "idVendor").write_text(f"{vendor}\n")
        interface = self.add(usb_device / "1-4:1.0", "usb", driver)
        (interface / "address").write_text(f"{mac}\n")
        (interface / "addr_assign_type").write_text(f"{mac_origin}\n")
        return interface

    def detect(self) -> NetworkType:
        return detect_type(self.class_net, "net0")


@pytest.fixture
def sysfs(tmp_path: Path) -> FakeSysfs:
    return FakeSysfs(tmp_path)


shared_driver = pytest.mark.parametrize("driver", ["cdc_ncm", "cdc_ether"])


@shared_driver
@pytest.mark.parametrize("phone_interface", [ADB, PTP])
def test_phone_known_by_its_other_interfaces(
    sysfs: FakeSysfs, driver: str, phone_interface: UsbInterface
) -> None:
    sysfs.add_usb(driver, LENOVO, phone_interface)
    assert sysfs.detect() is NetworkType.USB_TETHER


@shared_driver
def test_phone_known_by_vendor(sysfs: FakeSysfs, driver: str) -> None:
    sysfs.add_usb(driver, SAMSUNG, mac=MADE_UP_MAC)
    assert sysfs.detect() is NetworkType.USB_TETHER


@shared_driver
def test_adapter_known_by_vendor(sysfs: FakeSysfs, driver: str) -> None:
    sysfs.add_usb(driver, REALTEK)
    assert sysfs.detect() is NetworkType.ETHERNET


@shared_driver
def test_adapter_with_mac_changed_by_user(sysfs: FakeSysfs, driver: str) -> None:
    sysfs.add_usb(driver, REALTEK, mac=MADE_UP_MAC, mac_origin="3")
    assert sysfs.detect() is NetworkType.ETHERNET


@shared_driver
def test_no_signs_is_unclear(sysfs: FakeSysfs, driver: str) -> None:
    # A made-up MAC address alone must not decide.
    sysfs.add_usb(driver, LENOVO, mac=MADE_UP_MAC)
    assert sysfs.detect() is NetworkType.USB_NETWORK


@shared_driver
def test_conflicting_interface_is_unclear(sysfs: FakeSysfs, driver: str) -> None:
    sysfs.add_usb(driver, REALTEK, ADB)
    assert sysfs.detect() is NetworkType.USB_NETWORK


@shared_driver
def test_conflicting_mac_is_unclear(sysfs: FakeSysfs, driver: str) -> None:
    sysfs.add_usb(driver, REALTEK, mac=MADE_UP_MAC)
    assert sysfs.detect() is NetworkType.USB_NETWORK


@pytest.mark.parametrize(
    ("driver", "expected"),
    [
        ("rndis_host", NetworkType.USB_TETHER),
        ("ipheth", NetworkType.USB_TETHER),
        ("r8152", NetworkType.ETHERNET),
        ("ax88179_178a", NetworkType.ETHERNET),
        ("qmi_wwan", NetworkType.USB_NETWORK),
    ],
)
def test_driver_that_decides_alone(
    sysfs: FakeSysfs, driver: str, expected: NetworkType
) -> None:
    sysfs.add_usb(driver, LENOVO)
    assert sysfs.detect() is expected


def test_usb_wifi_stick_is_wifi(sysfs: FakeSysfs) -> None:
    (sysfs.add_usb("mt76x2u", REALTEK) / "phy80211").mkdir()
    assert sysfs.detect() is NetworkType.WIFI


def test_built_in_port_is_ethernet(sysfs: FakeSysfs, tmp_path: Path) -> None:
    device = tmp_path / "devices" / "pci0" / "0000:02:00.0"
    device.mkdir(parents=True)
    sysfs.add(device, "pci", "r8169")
    assert sysfs.detect() is NetworkType.ETHERNET


def test_virtual_interface(sysfs: FakeSysfs, tmp_path: Path) -> None:
    interface = tmp_path / "devices" / "virtual" / "net" / "net0"
    interface.mkdir(parents=True)
    (sysfs.class_net / "net0").symlink_to(interface)
    assert sysfs.detect() is NetworkType.VIRTUAL
