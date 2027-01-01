"""Find out whether the network, its DNS or the server is the problem."""

from dataclasses import replace

from downloader.netif.landmarks import reaches_internet
from downloader.netif.models import NetworkInterface
from downloader.netif.source import Platform
from downloader.probe.models import Outcome, Reply
from downloader.probe.request import after_redirect

# On a dead network the lookup fails, or the connection if the address was already
# known. So these two do not show yet what is broken.
_UNCLEAR = {
    Outcome.DNS_FAILED: "The internet works on this network, but the DNS lookup failed",
    Outcome.NOT_CONNECTED: (
        "The internet works on this network, but this server does not answer"
    ),
}


async def find_cause(
    platform: Platform, interface: NetworkInterface, reply: Reply
) -> Reply:
    """Test the network itself if the reply leaves open what is broken."""
    if reply.outcome not in _UNCLEAR:
        return reply
    works = await reaches_internet(platform, interface)
    if works is None:
        return reply
    outcome, message = reply.outcome, _UNCLEAR[reply.outcome]
    if not works:
        outcome = Outcome.NO_INTERNET
        message = "Nothing on the internet answers over this network"
        if explanation := await platform.diagnoser.explain(interface):
            message = f"{message}. {explanation}"
    if reply.answered:
        message = after_redirect(message)
    return replace(reply, outcome=outcome, message=message)
