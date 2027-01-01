"""The built dashboard: HTML, scripts, styles and fonts from inside the package."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import PurePosixPath

# Not the list of the system, which is different on each computer. With `nosniff`, a
# browser refuses a script or a style that has the wrong type.
_TYPES = {
    ".html": "text/html",
    ".js": "text/javascript",
    ".css": "text/css",
    ".woff2": "font/woff2",
    ".svg": "image/svg+xml",
    ".png": "image/png",
}
_UNKNOWN = "application/octet-stream"


@dataclass(frozen=True, slots=True)
class StaticFile:
    body: bytes
    content_type: str


@dataclass(frozen=True, slots=True)
class StaticFiles:
    """Everything is in memory, less than a megabyte.

    A name that is not here cannot be read, so no address can lead out of the folder.
    A new build also cannot mix old and new files while the server runs.
    """

    # None if `make build` was not run.
    index: StaticFile | None = None
    # By file name. Vite puts them all into one folder.
    assets: Mapping[str, StaticFile] = field(default_factory=dict)


def built_folder() -> Traversable:
    """Found through the package, so it works from any folder and in one binary."""
    return files("downloader") / "static"


def _read(file: Traversable) -> StaticFile:
    ending = PurePosixPath(file.name).suffix
    return StaticFile(file.read_bytes(), _TYPES.get(ending, _UNKNOWN))


def load_static(folder: Traversable) -> StaticFiles:
    """Blocks."""
    index, assets = folder / "index.html", folder / "assets"
    if not index.is_file():
        return StaticFiles()
    found = assets.iterdir() if assets.is_dir() else ()
    return StaticFiles(
        _read(index), {file.name: _read(file) for file in found if file.is_file()}
    )
