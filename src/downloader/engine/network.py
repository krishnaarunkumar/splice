"""Download pieces over one network, with several connections."""

import asyncio
import random
import time
from dataclasses import dataclass

import aiohttp

from downloader.engine.address import Address, AddressBook, NetworkRefusedError
from downloader.engine.checkpoint import Checkpoint
from downloader.engine.fetch import SupersededError, fetch_piece
from downloader.engine.member import Member, NetworkStatus, backoff
from downloader.engine.models import FileVersion, Limits, Piece
from downloader.engine.pieces import Attempt, PieceBoard
from downloader.engine.reply import FailureKind, RequestFailedError
from downloader.engine.storage import PartFile, write_at
from downloader.engine.tasks import finish_first
from downloader.netif.models import NetworkInterface
from downloader.netif.session import open_session
from downloader.netif.source import Platform, SystemCommandError


class _NetworkLeftError(Exception):
    """Too many failures in a row. The network may come back later."""


@dataclass(frozen=True, slots=True)
class PieceJob:
    """What the workers of all networks share."""

    board: PieceBoard
    part: PartFile
    checkpoint: Checkpoint
    connections: int
    limits: Limits


class NetworkDownload:
    def __init__(
        self,
        platform: Platform,
        interface: NetworkInterface,
        member: Member,
        job: PieceJob,
        addresses: AddressBook,
        expected: FileVersion,
    ) -> None:
        self._platform = platform
        self._interface = interface
        self._member = member
        self._job = job
        self._addresses = addresses
        self._expected = expected
        # Pieces whose connection broke. Was it the server or our own network? The
        # next good reply shows that the network is fine, so then they count.
        self._unexplained: list[Piece] = []

    async def run(self) -> None:
        """Returns when this network has to stop. Only errors that must end the
        whole download are raised."""
        member = self._member
        member.join()
        member.failures_in_a_row = 0
        member.status, member.note = NetworkStatus.DOWNLOADING, None
        try:
            await self._run_workers()
        except* NetworkRefusedError as errors:
            member.refuse(_first_text(errors))
        except* _NetworkLeftError as errors:
            member.status, member.note = NetworkStatus.STOPPED, _first_text(errors)
        except* SystemCommandError, OSError:
            member.status = NetworkStatus.STOPPED
            member.note = "The network could not be used"
        finally:
            member.leave()

    async def _run_workers(self) -> None:
        servers = await self._platform.dns_source.servers_for(self._interface)
        async with (
            open_session(
                self._interface.name, servers, self._platform.binder
            ) as session,
            # Its own group: an error here cancels only this network's workers.
            asyncio.TaskGroup() as group,
        ):
            for _ in range(self._job.connections):
                group.create_task(self._work(session))

    async def _work(self, session: aiohttp.ClientSession) -> None:
        while True:
            await self._wait_while_paused()
            attempt = await self._job.board.next_attempt(
                self._member.name, self._member.stats.connection_speed
            )
            if self._member.is_paused():
                # Another connection was told to wait while this one was idle.
                self._job.board.release(attempt)
                continue
            address = self._addresses.current
            # The piece is back in the queue before we wait or ask for an address.
            failure = await self._try_piece(session, attempt, address)
            if failure is not None:
                await self._recover(session, failure, attempt, address)

    async def _wait_while_paused(self) -> None:
        # Another reply can move the end of the pause, so an Event does not fit.
        while self._member.is_paused():  # noqa: ASYNC110
            await asyncio.sleep(self._member.paused_until - time.monotonic())
        if self._member.status is NetworkStatus.WAITING:
            self._member.status = NetworkStatus.DOWNLOADING

    async def _try_piece(
        self, session: aiohttp.ClientSession, attempt: Attempt, address: Address
    ) -> RequestFailedError | None:
        board = self._job.board
        try:
            data = await fetch_piece(
                session,
                address.url,
                attempt,
                self._expected,
                self._job.limits,
                count_bytes=self._member.stats.add_bytes,
                on_valid_reply=lambda: self._network_is_fine(address),
            )
            if board.claim(attempt):
                await finish_first(asyncio.create_task(self._store(attempt, data)))
        except SupersededError:
            return None
        except RequestFailedError as failure:
            self._note_failure(attempt, address, failure.kind)
            return failure
        finally:
            board.release(attempt)
        return None

    async def _store(self, attempt: Attempt, data: bytearray) -> None:
        seconds = time.monotonic() - attempt.started
        await asyncio.to_thread(write_at, self._job.part, data, attempt.piece.start)
        self._job.board.written(attempt)
        self._job.checkpoint.add(self._member.name, attempt.piece.size, attempt.piece)
        self._member.stats.add_speed(attempt.piece.size, seconds)
        self._member.failures_in_a_row = 0
        self._member.note = None

    def _network_is_fine(self, address: Address) -> None:
        address.has_worked = True
        broken, self._unexplained = self._unexplained, []
        for piece in broken:
            self._job.board.count_failure(piece)

    def _note_failure(
        self, attempt: Attempt, address: Address, kind: FailureKind
    ) -> None:
        """Decide what the failure says about the piece, not about the network.

        A busy server and a missing connection say nothing about it.
        """
        never_worked = (
            kind is FailureKind.ADDRESS_EXPIRED
            and address is self._addresses.current
            and not address.has_worked
        )
        if kind is FailureKind.BAD_REPLY or never_worked:
            self._job.board.avoid(attempt)
            self._job.board.count_failure(attempt.piece)
        elif kind is FailureKind.DROPPED:
            self._job.board.avoid(attempt)
            self._unexplained.append(attempt.piece)

    async def _recover(
        self,
        session: aiohttp.ClientSession,
        failure: RequestFailedError,
        attempt: Attempt,
        address: Address,
    ) -> None:
        if failure.kind is FailureKind.ADDRESS_EXPIRED:
            try:
                await self._addresses.renew(session, address)
            except RequestFailedError as error:
                failure = error
            else:
                if address.has_worked:
                    # A temporary address ran out. Nothing is wrong, so go on.
                    return
        await self._wait_after(failure, attempt.started)

    async def _wait_after(self, failure: RequestFailedError, started: float) -> None:
        member, limits = self._member, self._job.limits
        failures = member.add_failure(started)
        member.note = failure.message
        wait = backoff(failures, limits, random.uniform(0.75, 1.25))
        busy = failure.kind is FailureKind.BUSY
        if busy:
            # The server means this network, not only this connection.
            wait = wait if failure.retry_after is None else failure.retry_after
            member.pause(wait)
        if failures >= limits.network_failures:
            raise _NetworkLeftError(failure.message)
        if busy:
            member.status = NetworkStatus.WAITING
        else:
            await asyncio.sleep(wait)


def _first_text(errors: BaseExceptionGroup[Exception]) -> str:
    error: BaseException = errors
    while isinstance(error, BaseExceptionGroup):
        error = error.exceptions[0]
    return str(error)
