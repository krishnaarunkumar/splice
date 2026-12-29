"""A tiny DNS server for the test lab. It knows one name and logs each question."""

import argparse
import asyncio
import socket
import struct
import sys

TYPE_A = 1
CLASS_IN = 1
HEADER = struct.Struct("!HHHHHH")
QUESTION_END = struct.Struct("!HH")
RESPONSE_FLAGS = 0x8180  # An answer, with recursion available.
NAME_NOT_FOUND = 3
POINTER_TO_QUESTION = 0xC00C


def read_question(query: bytes) -> tuple[str, int, bytes]:
    """Return the name, the record type and the raw question."""
    labels: list[str] = []
    position = HEADER.size
    while length := query[position]:
        labels.append(query[position + 1 : position + 1 + length].decode("ascii"))
        position += 1 + length
    end = position + 1 + QUESTION_END.size
    record_type, _ = QUESTION_END.unpack(query[position + 1 : end])
    return ".".join(labels).lower(), record_type, query[HEADER.size : end]


def build_answer(query: bytes, known_name: str, address: str) -> bytes:
    name, record_type, question = read_question(query)
    query_id = HEADER.unpack_from(query)[0]
    if name != known_name:
        flags = RESPONSE_FLAGS | NAME_NOT_FOUND
        return HEADER.pack(query_id, flags, 1, 0, 0, 0) + question
    if record_type != TYPE_A:
        return HEADER.pack(query_id, RESPONSE_FLAGS, 1, 0, 0, 0) + question
    # A lifetime of 0 stops caching, so that every test really asks.
    record = struct.pack("!HHHIH", POINTER_TO_QUESTION, TYPE_A, CLASS_IN, 0, 4)
    header = HEADER.pack(query_id, RESPONSE_FLAGS, 1, 1, 0, 0)
    return header + question + record + socket.inet_aton(address)


class DnsServer(asyncio.DatagramProtocol):
    def __init__(self, known_name: str, address: str) -> None:
        self._known_name = known_name
        self._address = address
        self._transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        assert isinstance(transport, asyncio.DatagramTransport)
        self._transport = transport

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        assert self._transport is not None
        try:
            name = read_question(data)[0]
            answer = build_answer(data, self._known_name, self._address)
        except IndexError, struct.error, UnicodeDecodeError:
            return  # Not a DNS question, so there is nothing to answer.
        print("query", name)
        self._transport.sendto(answer, addr)


async def serve(host: str, port: int, name: str, address: str) -> None:
    loop = asyncio.get_running_loop()
    transport, _ = await loop.create_datagram_endpoint(
        lambda: DnsServer(name, address), local_addr=(host, port)
    )
    try:
        print(f"ready on {host}:{port}")
        await asyncio.Event().wait()
    finally:
        transport.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=53)
    parser.add_argument("--name", required=True)
    parser.add_argument("--address", required=True)
    args = parser.parse_args()
    # The lab reads the log while the server runs.
    sys.stdout.reconfigure(line_buffering=True)  # type: ignore[union-attr]
    asyncio.run(serve(args.host, args.port, args.name, args.address))


if __name__ == "__main__":
    main()
