"""A video file: what it is, and that it stays what it was between the question and the last byte sent."""

from __future__ import annotations

import hashlib
import struct
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Final

from night_editor.files import FileError, local

ENDINGS: Final = {".mp4", ".m4v", ".mov"}  # they also decide which program plays it
_BOXES_MOST: Final = 1000
_PLACES: Final = (b"\xa9xyz", b"com.apple.quicktime.location")
_PIECE: Final = 1024 * 1024


@dataclass(frozen=True, slots=True)
class Film:
    path: Path
    size: int
    sha256: str
    width: int
    height: int
    seconds: int
    says_where: bool  # it carries the place it was taken at

    @property
    def about(self) -> str:
        hours, rest = divmod(self.seconds, 3600)
        long = f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours else f"{rest // 60}:{rest % 60:02d}"
        return f"{self.width} \u00d7 {self.height}, {long} long, {self.size / 1024 / 1024:,.1f} MB"


def look_at(file: str) -> Film:
    path = local(file)
    if path.suffix.lower() not in ENDINGS:
        raise FileError("only MP4 and MOV files can be uploaded")
    try:
        with path.open("rb") as opened:
            size = opened.seek(0, 2)
            width, height, seconds, says_where = _read_moov(opened, size)
            opened.seek(0)
            seen = hashlib.sha256()
            while piece := opened.read(_PIECE):
                seen.update(piece)
    except OSError:
        raise FileError(f"{path.name} cannot be read") from None
    except (struct.error, ValueError, IndexError):
        raise FileError(f"{path.name} is not a whole MP4 or MOV video") from None
    return Film(path, size, seen.hexdigest(), width, height, seconds, says_where)


# --- MP4 and MOV are boxes in boxes: four bytes for the size, four for the name ---------------------------------------


def _boxes(file: BinaryIO, start: int, end: int) -> Iterator[tuple[bytes, int, int]]:
    for _ in range(_BOXES_MOST):
        if start + 8 > end:
            return
        file.seek(start)
        size, name = struct.unpack(">I4s", file.read(8))
        head = 8
        if size == 1:  # a large one has its size behind the name
            (size,), head = struct.unpack(">Q", file.read(8)), 16
        elif size == 0:  # the last one may go on to the end
            size = end - start
        if size < head or start + size > end:
            raise ValueError("a box is cut off")
        yield name, start + head, start + size
        start += size


def _inside(file: BinaryIO, where: tuple[int, int], *names: bytes) -> list[tuple[int, int]]:
    """All boxes one gets to by these names, one in the other."""
    found = [where]
    for name in names:
        found = [(a, b) for start, end in found for n, a, b in _boxes(file, start, end) if n == name]
    return found


def _bytes(file: BinaryIO, where: tuple[int, int], most: int = 4096) -> bytes:
    file.seek(where[0])
    return file.read(min(where[1] - where[0], most))


def _read_moov(file: BinaryIO, size: int) -> tuple[int, int, int, bool]:
    whole = (0, size)
    if not _inside(file, whole, b"ftyp") or not _inside(file, whole, b"mdat"):
        raise ValueError("not a video")
    moov = _inside(file, whole, b"moov")[0]
    head = _bytes(file, _inside(file, moov, b"mvhd")[0])
    scale, long = struct.unpack_from(">IQ", head, 20) if head[0] else struct.unpack_from(">II", head, 12)
    for track in _inside(file, moov, b"trak"):
        if any(_bytes(file, h)[8:12] == b"vide" for h in _inside(file, track, b"mdia", b"hdlr")):
            shape = _bytes(file, _inside(file, track, b"tkhd")[0])
            _, turned = struct.unpack_from(">ii", shape, len(shape) - 44)
            width, height = (n >> 16 for n in struct.unpack_from(">II", shape, len(shape) - 8))
            if not width or not height or not scale:
                break
            if turned:  # a phone held upright films lying down and writes "turn me"
                width, height = height, width
            told = _bytes(file, moov, 64 * 1024 * 1024)
            return width, height, round(long / scale), any(p in told for p in _PLACES)
    raise ValueError("no picture in it")
