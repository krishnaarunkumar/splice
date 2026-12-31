"""The data that describes a network."""

from dataclasses import dataclass
from enum import StrEnum


class NetworkType(StrEnum):
    WIFI = "Wi-Fi"
    ETHERNET = "Ethernet"
    USB_TETHER = "USB tether"
    # Phone or adapter: the system information does not settle it.
    USB_NETWORK = "USB network"
    VIRTUAL = "Virtual"


class Reachability(StrEnum):
    CHECKING = "checking"
    ONLINE = "online"
    LOGIN_PAGE = "login page"
    OFFLINE = "offline"


@dataclass(frozen=True, slots=True)
class NetworkIdentity:
    """Which phone, Wi-Fi or adapter it is, whatever its interface is called."""

    # Equal keys mean the same network. Serial numbers and MAC addresses are hashed.
    key: str
    # For the user to read.
    label: str
    # False if we only have the interface name, which another network may get later.
    recognised: bool = True

    @classmethod
    def by_name(cls, name: str) -> NetworkIdentity:
        return cls(f"name:{name}", name, recognised=False)


@dataclass(frozen=True, slots=True)
class NetworkInterface:
    name: str
    ip: str
    # A point-to-point link has a default route but no gateway address.
    gateway: str | None
    type: NetworkType
    # Part of the comparison: another Wi-Fi on the same interface is another network.
    known_as: NetworkIdentity | None = None

    @property
    def identity(self) -> NetworkIdentity:
        return self.known_as or NetworkIdentity.by_name(self.name)


@dataclass(frozen=True, slots=True)
class InternetStatus:
    reachability: Reachability
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class NetworkReport:
    interface: NetworkInterface
    status: InternetStatus
