"""Decide whether an unfinished download may be continued.

The database alone is never trusted: the part file and the server are both checked.
"""

import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path

from downloader.engine.models import Checksum, DownloadError, ErrorCode, FileVersion
from downloader.engine.pieces import PieceMap, show_saved, split_file
from downloader.engine.storage import PartFile, PartProblem, reopen_part_file
from downloader.probe.headers import clean
from downloader.probe.models import NetworkCheck
from downloader.store.models import PartRecord


@dataclass(frozen=True, slots=True)
class ResumeOptions:
    # Skips the inode check, and nothing else.
    same_file: bool = False
    # Start from zero. The user has agreed that the part file is deleted.
    restart: bool = False
    # The user was told that the part file may be another file, and agreed again.
    delete_replaced: bool = False


class ResumeRefusedError(DownloadError):
    """Continuing could give a broken file. The user decides what happens next."""

    code = ErrorCode.CANNOT_CONTINUE

    def __init__(self, reason: str, code: ErrorCode | None = None) -> None:
        super().__init__(f"{reason}\nNothing was deleted.", code)


@dataclass(frozen=True, slots=True)
class Existing:
    """What an earlier run left behind."""

    part: PartRecord
    # Each piece number, and the number of the network that fetched it.
    pieces: Mapping[int, int]

    @property
    def done_bytes(self) -> int:
        size, piece_size = self.part.version.size, self.part.piece_size
        if size is None or piece_size is None:
            return 0
        return sum(
            piece.size
            for piece in split_file(size, piece_size)
            if piece.index in self.pieces
        )

    @property
    def is_whole(self) -> bool:
        return self.done_bytes == self.part.version.size

    def show(self) -> PieceMap:
        return show_part(self.part, self.pieces)

    def open(self, *, same_file: bool) -> PartFile:
        """Blocks. Refuses a file that is not surely the one we wrote."""
        part = self.part
        path = clean(str(part.path))
        if part.piece_size is None or part.version.size is None:
            raise ResumeRefusedError(
                "This server could not send the file in parts, so the unfinished file "
                f"cannot be continued: {path}",
            )
        opened = reopen_part_file(
            part.path,
            part.wanted_name,
            part.version.size,
            None if same_file else part.inode,
            # A kill can come after the file was recorded, but before it got its size.
            may_be_empty=not self.pieces,
        )
        match opened:
            case PartFile():
                return opened
            case PartProblem.MISSING:
                raise ResumeRefusedError(f"The unfinished file is not there: {path}")
            case PartProblem.WRONG_SIZE:
                raise ResumeRefusedError(
                    f"Something changed the size of the unfinished file: {path}",
                )
            case PartProblem.OTHER_INODE:
                raise ResumeRefusedError(
                    "The unfinished file may have been replaced, because its inode "
                    f"number is different: {path}\nIt may still be good: FAT and exFAT "
                    "drives can change this number when they are connected again.",
                    ErrorCode.PART_MAY_BE_ANOTHER,
                )


def show_part(part: PartRecord, completed: Mapping[int, int]) -> PieceMap:
    size, piece_size = part.version.size, part.piece_size
    if size is None or piece_size is None:
        return PieceMap()
    count = len(split_file(size, piece_size))
    return PieceMap(show_saved(count, completed), piece_size)


class Match(Enum):
    ETAG = auto()
    DATE = auto()
    # The content may be different all the same.
    SIZE_ONLY = auto()
    DIFFERENT = auto()


def compare(saved: FileVersion, found: FileVersion) -> Match:
    if saved.size is None or saved.size != found.size or saved.difference(found):
        return Match.DIFFERENT
    if saved.etag and found.etag:
        return Match.ETAG
    if saved.last_modified and found.last_modified:
        return Match.DATE
    return Match.SIZE_ONLY


def choose_matching(
    existing: Existing,
    checks: Sequence[NetworkCheck],
    checksum: Checksum | None,
    *,
    same_file: bool,
) -> tuple[list[NetworkCheck], str | None]:
    """The networks that still offer the same file, best proof first, and a warning."""
    saved = existing.part.version
    matches: dict[Match, list[NetworkCheck]] = {match: [] for match in Match}
    differences: list[str] = []
    for check in checks:
        assert check.reply.file is not None
        found = FileVersion.of(check.reply.file)
        matches[compare(saved, found)].append(check)
        differences.append(saved.difference(found) or "")
    proven = matches[Match.ETAG] + matches[Match.DATE]
    same = proven + matches[Match.SIZE_ONLY]
    if not checks:
        raise ResumeRefusedError(
            "The server does not send parts of the file now, so it cannot be "
            "continued. This may be temporary, so you can also try again later.",
        )
    if not same:
        raise ResumeRefusedError(
            f"The file on the server has changed ({differences[0]}). Parts of two "
            "files do not fit together.",
        )
    if matches[Match.ETAG]:
        return same, None
    if proven:
        return same, (
            "The server gives no ETag to compare. The size and the date of the file "
            "are unchanged."
        )
    if same_file:
        raise ResumeRefusedError(
            "Only the size of the file on the server can be compared. To trust the "
            "unfinished file, the ETag or Last-Modified date must be the same too.",
        )
    if checksum is None:
        raise ResumeRefusedError(
            "Only the size of the file on the server can be compared, so it may have "
            "changed, and no checksum was given that would show it.",
        )
    return same, (
        "Only the size of the file on the server could be compared. The checksum will "
        "decide at the end."
    )


def accept_new_link(
    saved: FileVersion, checks: Sequence[NetworkCheck], checksum: Checksum | None
) -> tuple[FileVersion, str | None]:
    """Gives the version that later replies must match, and perhaps a warning."""
    if not checks:
        raise DownloadError(
            "The new link does not send parts of the file, so it cannot continue this "
            "download. The old link was kept.",
            ErrorCode.NEW_LINK_REFUSED,
        )
    found = [FileVersion.of(check.reply.file) for check in checks if check.reply.file]
    if any(compare(saved, version) is Match.ETAG for version in found):
        return saved, None
    same_size = [version for version in found if version.size == saved.size]
    if not same_size:
        raise DownloadError(
            f"The new link gives another file: it has {found[0].size:,} bytes instead "
            f"of {saved.size:,}. The old link was kept.",
            ErrorCode.NEW_LINK_REFUSED,
        )
    if checksum is None:
        raise DownloadError(
            "The new link gives a file of the same size, but not the same ETag, so it "
            "may be another file. No checksum was given that would show it. The old "
            "link was kept.",
            ErrorCode.NEW_LINK_REFUSED,
        )
    # From now on, the ETag of the new server is the one to compare.
    return same_size[0], (
        "Only the size is the same, not the ETag. The checksum will decide at the end: "
        "if this is another file, the download fails and has to start again."
    )


def was_moved(part: PartRecord, final_path: Path) -> bool:
    """Blocks. True if a kill came between the rename and the last record."""
    try:
        found = final_path.lstat()
        # Usually the old name is gone. On some drives the file can have both for a
        # moment. Any other file there means that ours was not moved.
        if os.path.lexists(part.path) and not os.path.samestat(
            part.path.lstat(), found
        ):
            return False
    except OSError:
        return False
    # Moving keeps the inode. A file of the user at this name has another one.
    return found.st_ino == part.inode and part.version.size in (None, found.st_size)
