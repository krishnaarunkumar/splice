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
class NetworkInterface:
    name: str
    ip: str
    # A point-to-point link has a default route but no gateway address.
    gateway: str | None
    type: NetworkType


@dataclass(frozen=True, slots=True)
class InternetStatus:
    reachability: Reachability
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class NetworkReport:
    interface: NetworkInterface
    status: InternetStatus
