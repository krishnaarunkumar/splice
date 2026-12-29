"""Read the default routes."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from downloader.netif.commands_linux import run_json_command

UNUSABLE_FLAGS = {"dead", "linkdown"}


@dataclass(frozen=True, slots=True)
class DefaultRoute:
    interface_name: str
    gateway: str | None
    preferred_ip: str | None
    # Linux prefers the route with the lowest metric.
    metric: int


def parse_default_routes(data: Iterable[Mapping[str, object]]) -> list[DefaultRoute]:
    """Turn `ip -j -4 route show default` into routes, best first."""
    routes: list[DefaultRoute] = []
    for entry in data:
        hops = entry.get("nexthops")
        # A multipath route lists its interfaces under "nexthops".
        for hop in hops if isinstance(hops, list) else [entry]:
            route = _parse_hop(entry, hop)
            if route is not None:
                routes.append(route)
    return sorted(routes, key=lambda route: route.metric)


def _parse_hop(
    entry: Mapping[str, object], hop: Mapping[str, object]
) -> DefaultRoute | None:
    name = hop.get("dev")
    flags = hop.get("flags")
    if not isinstance(name, str):
        return None
    if isinstance(flags, list) and UNUSABLE_FLAGS.intersection(flags):
        return None
    gateway = hop.get("gateway")
    preferred_ip = entry.get("prefsrc")
    metric = entry.get("metric")
    return DefaultRoute(
        interface_name=name,
        gateway=gateway if isinstance(gateway, str) else None,
        preferred_ip=preferred_ip if isinstance(preferred_ip, str) else None,
        metric=metric if isinstance(metric, int) else 0,
    )


async def read_default_routes() -> list[DefaultRoute]:
    return parse_default_routes(
        await run_json_command("ip", "-j", "-4", "route", "show", "default")
    )
