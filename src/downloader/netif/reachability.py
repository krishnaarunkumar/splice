"""Check whether one network really reaches the internet."""

import aiohttp

from downloader.netif.landmarks import reaches_internet
from downloader.netif.models import InternetStatus, NetworkInterface, Reachability
from downloader.netif.session import open_session
from downloader.netif.source import Platform
from downloader.netif.stage import Progress, Stage

# Plain HTTP on purpose: a Wi-Fi login page can answer it, so we can detect one.
DEFAULT_CHECK_URL = "http://connectivitycheck.gstatic.com/generate_204"
CHECK_TIMEOUT = aiohttp.ClientTimeout(total=10)


_TOO_SLOW = {
    Stage.LOOKING_UP: "DNS lookup failed: no answer in time",
    Stage.CONNECTING: "no connection in time",
}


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


async def request_check(
    session: aiohttp.ClientSession, url: str, progress: Progress | None = None
) -> InternetStatus:
    progress = progress or Progress()
    try:
        async with session.get(
            url,
            allow_redirects=False,
            timeout=CHECK_TIMEOUT,
            trace_request_ctx=progress,
        ) as response:
            return classify_status(response.status)
    except aiohttp.ClientConnectorDNSError as error:
        return _offline(f"DNS lookup failed: {error.os_error}")
    except TimeoutError:
        return _offline(_TOO_SLOW.get(progress.stage, "no answer in time"))
    except aiohttp.InvalidURL:
        return _offline("the check address is not valid")
    except (aiohttp.ClientError, OSError) as error:
        # The error text may contain the URL, so report only the kind of error.
        return _offline(f"connection failed ({type(error).__name__})")


async def _compare_with_landmarks(
    platform: Platform, interface: NetworkInterface
) -> str | None:
    """Tell a dead network from a DNS problem or a check address that is down."""
    works = await reaches_internet(platform, interface)
    if works is None:
        return None
    if works:
        return "The network itself works: other internet addresses do answer"
    return "Nothing else on the internet answers over this network either"


async def check_internet(
    platform: Platform, interface: NetworkInterface, url: str
) -> InternetStatus:
    servers = await platform.dns_source.servers_for(interface)
    progress = Progress()
    async with open_session(interface.name, servers, platform.binder) as session:
        status = await request_check(session, url, progress)
    if status.reachability is not Reachability.OFFLINE:
        return status
    explanation = await platform.diagnoser.explain(interface)
    if explanation is None and progress.stage < Stage.CONNECTED:
        explanation = await _compare_with_landmarks(platform, interface)
    if explanation is None:
        return status
    return _offline(f"{status.reason}. {explanation}")
