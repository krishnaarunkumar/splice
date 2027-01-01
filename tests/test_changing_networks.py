"""Another Wi-Fi on the same interface, and a phone on another USB port."""

import asyncio
from dataclasses import dataclass
from pathlib import Path

from aiohttp import web
from engine_fakes import (
    Bench,
    FileServer,
    bench,
    check_saved,
    is_check,
    random_file,
    saved_state,
)
from fakes import FakeNetworks, FixedDiagnoser, NoDnsServers
from link_fakes import SourceAddressBinder, source_address

from downloader.engine.downloader import Download, Progress, saved_progress
from downloader.engine.member import NetworkStatus
from downloader.engine.pieces import ShownState
from downloader.netif.models import NetworkIdentity, NetworkInterface, NetworkType
from downloader.netif.source import Platform
from downloader.store.models import Seat

HOME = NetworkIdentity("wifi:Home", "Home")
CAFE = NetworkIdentity("wifi:Cafe", "Cafe")
PHONE = NetworkIdentity("usb:1", "My phone")


@dataclass
class Changing:
    """Networks that a test can change. The server sees each address as a number."""

    source: FakeNetworks
    addresses: dict[str, str]
    platform: Platform

    def connect(self, name: str, identity: NetworkIdentity, number: int) -> None:
        self.disconnect(name)
        address = source_address(number)
        self.addresses[name] = address
        self.source.interfaces.append(
            # The same IP address everywhere, as with two similar routers.
            NetworkInterface(name, "10.0.0.5", None, NetworkType.WIFI, identity)
        )

    def disconnect(self, name: str) -> None:
        self.source.interfaces = [
            item for item in self.source.interfaces if item.name != name
        ]


def changing() -> Changing:
    source, addresses = FakeNetworks(), dict[str, str]()
    return Changing(
        source,
        addresses,
        Platform(source, NoDnsServers(), SourceAddressBinder(addresses),
                 FixedDiagnoser()),
    )  # fmt: skip


def _count_done(download: Download) -> int:
    pieces = download.piece_map().pieces
    return sum(piece.state is ShownState.DONE for piece in pieces)


async def until_pieces(download: Download, count: int) -> None:
    async with asyncio.timeout(10):
        while _count_done(download) < count:  # noqa: ASYNC110
            await asyncio.sleep(0.005)


async def numbers(item: Bench) -> dict[str, int]:
    return {
        record.identity.label: number
        for number, record in (await item.store.networks.all()).items()
    }


async def test_other_wifi_is_one_network_leaving_and_another_joining(
    tmp_path: Path,
) -> None:
    server = FileServer(random_file(), pause={0: 0.004, 1: 0.001})
    net = changing()
    net.connect("wlan0", HOME, 0)
    async with bench(server, tmp_path, net.platform) as item:
        download = await item.again()
        running = asyncio.create_task(download.run())
        await until_pieces(download, 2)
        net.connect("wlan0", CAFE, 1)
        check_saved(await running, server)
        ids = await numbers(item)
        await item.store.networks.set_daily_limit(ids["Cafe"], 5000)
        limits = {
            record.identity.label: record.daily_limit
            for record in (await item.store.networks.all()).values()
        }
    # The new Wi-Fi was asked for the link before it got a piece.
    cafe = [wanted for number, _, wanted in server.requests if number == 1]
    assert cafe[0] == "bytes=0-0"
    assert limits == {"Home": None, "Cafe": 5000}

    home, other = download.progress().networks
    assert (home.name, home.label, home.status) == (
        "wlan0", "Home", NetworkStatus.DISCONNECTED,
    )  # fmt: skip
    assert (other.name, other.label) == ("wlan0", "Cafe")
    assert home.pieces >= 2
    assert home.pieces + other.pieces == 8

    saved = await saved_state(tmp_path)
    used = {usage.network: usage.bytes_used for usage in saved.usage}
    assert used == {ids["Home"]: home.bytes_used, ids["Cafe"]: other.bytes_used}
    # The map and the counts tell the same story.
    by_network = [piece.network for piece in download.piece_map().pieces]
    assert by_network.count(ids["Home"]) == home.pieces
    assert by_network.count(ids["Cafe"]) == other.pieces


async def test_other_wifi_with_another_file_gets_no_piece(tmp_path: Path) -> None:
    async def trick(request: web.Request, network: int) -> web.StreamResponse | None:
        if network == 1:
            return web.Response(
                status=206, body=b"x",
                headers={"Content-Range": "bytes 0-0/77", "ETag": '"other"'},
            )  # fmt: skip
        return None

    server = FileServer(random_file(), trick, pause={0: 0.004})
    net = changing()
    net.connect("wlan0", HOME, 0)
    async with bench(server, tmp_path, net.platform) as item:
        download = await item.again()
        running = asyncio.create_task(download.run())
        await until_pieces(download, 1)
        net.connect("wlan0", CAFE, 1)
        async with asyncio.timeout(5):
            while len(download.progress().networks) < 2:  # noqa: ASYNC110
                await asyncio.sleep(0.005)
        net.connect("wlan0", HOME, 0)
        check_saved(await running, server)
    home, other = download.progress().networks
    assert (home.pieces, other.pieces) == (8, 0)
    # Back at home, the old entry goes on.
    assert (home.label, other.label) == ("Home", "Cafe")


async def test_other_wifi_during_a_download_in_one_go(tmp_path: Path) -> None:
    """It starts from zero over the new Wi-Fi, after asking for the link again."""

    async def trick(request: web.Request, network: int) -> web.StreamResponse:
        response = web.StreamResponse(headers=server.headers())
        response.content_length = len(server.data)
        await response.prepare(request)
        if network == 0 and not is_check(request):
            await response.write(server.data[:1000])
            net.connect("wlan0", CAFE, 1)
            assert request.transport is not None
            request.transport.abort()
            return response
        await response.write(server.data)
        return response

    server = FileServer(random_file(300_000), trick)
    net = changing()
    net.connect("wlan0", HOME, 0)
    async with bench(server, tmp_path, net.platform) as item:
        download = await item.again()
        check_saved(await download.run(), server)
    assert [number for number, *_ in server.requests] == [0, 0, 1, 1]
    home, cafe = download.progress().networks
    assert (home.label, home.saved_bytes) == ("Home", 0)
    assert (cafe.label, cafe.saved_bytes) == ("Cafe", len(server.data))


async def test_phone_keeps_its_number_on_another_port(tmp_path: Path) -> None:
    server = FileServer(random_file(), pause={0: 0.003})
    net = changing()
    net.connect("enp5s0u1", PHONE, 0)
    async with bench(server, tmp_path, net.platform) as item:
        download = await item.again()
        running = asyncio.create_task(download.run())
        await until_pieces(download, 2)
        net.disconnect("enp5s0u1")
        net.connect("enp5s0u2", PHONE, 0)
        check_saved(await running, server)
        assert list(await numbers(item)) == ["My phone"]
    (phone,) = download.progress().networks
    assert (phone.name, phone.pieces) == ("enp5s0u2", 8)
    assert {piece.network for piece in download.piece_map().pieces} == {phone.id}


async def test_two_connected_networks_that_look_the_same(tmp_path: Path) -> None:
    """Two hotspots called AndroidAP: both work, and they count as one."""
    server = FileServer(random_file(), pause={0: 0.001, 1: 0.001})
    net = changing()
    hotspot = NetworkIdentity("wifi:AndroidAP", "AndroidAP")
    net.connect("wlan0", hotspot, 0)
    net.connect("wlan1", hotspot, 1)
    async with bench(server, tmp_path, net.platform) as item:
        download = await item.again()
        check_saved(await download.run(), server)
    first, second = download.progress().networks
    assert first.id == second.id
    assert {number for number, *_ in server.requests} == {0, 1}
    assert first.pieces + second.pieces == 12
    saved = await saved_state(tmp_path)
    assert saved.total("bytes_used") == first.bytes_used + second.bytes_used


async def test_colours_survive_a_pause(tmp_path: Path) -> None:
    server = FileServer(random_file(), pause={0: 0.003, 1: 0.003})
    async with bench(server, tmp_path) as item:
        await item.pause_early()
        before = await item.store.completed_pieces(item.number)
        assert before
        assert 0 not in before.values()
        download = await item.again()
        await download.run()
        after = download.piece_map().pieces
    assert {index: after[index].network for index in before} == before


def seats(progress: Progress) -> dict[str, Seat | None]:
    return {item.label: item.seat for item in progress.networks}


async def until_seen(download: Download, label: str, status: NetworkStatus) -> None:
    async with asyncio.timeout(10):
        while status not in [  # noqa: ASYNC110
            item.status for item in download.progress().networks if item.label == label
        ]:
            await asyncio.sleep(0.005)


async def test_phone_unplugged_before_its_first_piece_keeps_its_place(
    tmp_path: Path,
) -> None:
    """Also after another network joined, a pause, and on another USB port."""
    hold = asyncio.Event()

    async def trick(request: web.Request, network: int) -> web.StreamResponse | None:
        if network == 1 and not is_check(request):
            # The phone never brings a byte of the file.
            await hold.wait()
        return None

    server = FileServer(random_file(), trick, pause={0: 0.01, 2: 0.01})
    net = changing()
    net.connect("wlan0", HOME, 0)
    async with bench(server, tmp_path, net.platform) as item:
        download = await item.again()
        running = asyncio.create_task(download.run())
        await until_pieces(download, 1)
        net.connect("usb0", PHONE, 1)
        await until_seen(download, "My phone", NetworkStatus.DOWNLOADING)
        net.disconnect("usb0")
        await until_seen(download, "My phone", NetworkStatus.DISCONNECTED)
        net.connect("wlan1", CAFE, 2)
        await until_seen(download, "Cafe", NetworkStatus.DOWNLOADING)

        expected = {"Home": Seat(1, 0), "My phone": Seat(2, 1), "Cafe": Seat(3, 2)}
        assert seats(download.progress()) == expected
        phone = download.progress().networks[1]
        assert (phone.pieces, phone.saved_bytes) == (0, 0)
        download.pause()
        await asyncio.wait({running})
        # Only the database knows it now, as after a restart of the server.
        saved = await saved_progress(item.store, await item.record())
        assert seats(saved) == expected

        hold.set()
        net.disconnect("wlan0")
        net.connect("usb7", PHONE, 1)
        download = await item.again()
        check_saved(await download.run(), server)
        assert seats(download.progress()) == expected
        assert download.progress().networks[1].pieces > 0


async def test_an_earlier_network_stays_when_only_one_can_go_on(tmp_path: Path) -> None:
    """One that gets another file now is not used, but its row does not disappear."""
    changed = False

    async def trick(request: web.Request, network: int) -> web.StreamResponse | None:
        if network == 1 and changed:
            return web.Response(
                status=206, body=b"x",
                headers={"Content-Range": "bytes 0-0/77", "ETag": '"other"'},
            )  # fmt: skip
        return None

    server = FileServer(random_file(), trick, pause={0: 0.005, 1: 0.005})
    net = changing()
    net.connect("wlan0", HOME, 0)
    net.connect("usb0", PHONE, 1)
    async with bench(server, tmp_path, net.platform) as item:
        await item.pause_early()
        changed = True
        download = await item.again()
        check_saved(await download.run(), server)
    found = {part.label: part for part in download.progress().networks}
    assert seats(download.progress()) == {"Home": Seat(1, 0), "My phone": Seat(2, 1)}
    assert found["My phone"].status is NetworkStatus.STOPPED
