"""A small file server for the test lab. It supports range requests."""

import argparse
import asyncio
import sys
import time
from pathlib import Path

from aiohttp import web
from aiohttp.abc import AbstractAccessLogger

DIRECTORY = web.AppKey("directory", Path)


class PathOnlyLogger(AbstractAccessLogger):
    """aiohttp's normal access log would also print query strings."""

    def log(
        self, request: web.BaseRequest, response: web.StreamResponse, seconds: float
    ) -> None:
        wanted = request.headers.get("Range", "-")
        # The start, because a line is written only when the reply has ended.
        started = f"started={time.monotonic() - seconds:.3f}"
        line = (request.remote, request.method, request.path, wanted, response.status)
        print(*line, started)


async def send_file(request: web.Request) -> web.StreamResponse:
    # Only plain names, so that nothing outside the directory can be read.
    path = request.app[DIRECTORY] / Path(request.match_info["name"]).name
    if not await asyncio.to_thread(path.is_file):
        raise web.HTTPNotFound
    # FileResponse handles Range, If-Range, HEAD and unsatisfiable ranges.
    return web.FileResponse(path)


async def answer_check(_: web.Request) -> web.Response:
    """Stands in for the internet check address."""
    return web.Response(status=204)


def create_app(directory: Path) -> web.Application:
    app = web.Application()
    app[DIRECTORY] = directory
    app.router.add_get("/files/{name}", send_file)
    app.router.add_get("/generate_204", answer_check)
    return app


async def serve(host: str, port: int, directory: Path) -> None:
    runner = web.AppRunner(create_app(directory), access_log_class=PathOnlyLogger)
    await runner.setup()
    try:
        await web.TCPSite(runner, host, port).start()
        print(f"ready on {host}:{port}")
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()
    # The lab reads the log while the server runs.
    sys.stdout.reconfigure(line_buffering=True)  # type: ignore[union-attr]
    asyncio.run(serve(args.host, args.port, args.directory))


if __name__ == "__main__":
    main()
