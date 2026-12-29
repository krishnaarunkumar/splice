"""Check whether one network really reaches the internet."""

import aiohttp

from downloader.netif.models import InternetStatus, NetworkInterface, Reachability
from downloader.netif.session import open_session
from downloader.netif.source import Platform

# Plain HTTP on purpose: a Wi-Fi login page can answer it, so we can detect one.
DEFAULT_CHECK_URL = "http://connectivitycheck.gstatic.com/generate_204"
CHECK_TIMEOUT = aiohttp.ClientTimeout(total=10)


def _offline(reason: str) -> InternetStatus:
    return InternetStatus(Reachability.OFFLINE, reason)


def classify_status(status: int) -> InternetStatus:
    """The check address answers 204. Anything else comes from somebody else."""
    if status == 204:
        return InternetStatus(Reachability.ONLINE)
    if status < 400 or status == 511:
        return InternetStatus(
            Reachability.LOGIN_PAGE, "open a browser on this network and sign in"
        )
    return _offline(f"the check address answered HTTP {status}")


async def request_check(session: aiohttp.ClientSession, url: str) -> InternetStatus:
    try:
        async with session.get(
            url, allow_redirects=False, timeout=CHECK_TIMEOUT
        ) as response:
            return classify_status(response.status)
    except aiohttp.ClientConnectorDNSError as error:
        return _offline(f"DNS lookup failed: {error.os_error}")
    except TimeoutError:
        return _offline("no answer in time")
    except aiohttp.InvalidURL:
        return _offline("the check address is not valid")
    except (aiohttp.ClientError, OSError) as error:
        # The error text may contain the URL, so report only the kind of error.
        return _offline(f"connection failed ({type(error).__name__})")


async def check_internet(
    platform: Platform, interface: NetworkInterface, url: str
) -> InternetStatus:
    servers = await platform.dns_source.servers_for(interface)
    async with open_session(interface.name, servers, platform.binder) as session:
        status = await request_check(session, url)
    if status.reachability is not Reachability.OFFLINE:
        return status
    explanation = await platform.diagnoser.explain(interface)
    if explanation is None:
        return status
    return _offline(f"{status.reason}. {explanation}")
