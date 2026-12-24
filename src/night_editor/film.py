"""A video file: what it is, and that it stays what it was between the question and the last byte sent."""

from __future__ import annotations

import hashlib
import struct
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Final

from night_editor.files import FileError, local

ENDINGS: Final = {".mp4", ".m4v", ".mov"}  # they also decide which program plays it
_BOXES_MOST: Final = 1000
_PLACES: Final = (b"\xa9xyz", b"com.apple.quicktime.location", b"loci", b"gpmd", b"GPSLatitude")
_PIECE: Final = 4 * 1024 * 1024
_SIDE_MOST: Final = 8192  # more than YouTube shows
_FIRST_BOX_MOST: Final = 1024  # it only names the format; a second file could hide in a large one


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


def look_at(file: str, check: Callable[[], None] = lambda: None) -> Film:
    """`check` raises when nobody waits any more: a large file takes a while."""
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
                check()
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
    whole = list(_boxes(file, 0, size))
    if not whole or whole[0][0] != b"ftyp" or whole[0][2] - whole[0][1] > _FIRST_BOX_MOST:
        raise ValueError("another format may come first")
    names = [name for name, _, _ in whole]
    if b"moof" in names:
        raise FileError("the video is saved in pieces (fragmented MP4), and nothing in it says how long it is")
    if b"mdat" not in names or names.count(b"moov") != 1:
        raise ValueError("not a video")
    moov = next((start, end) for name, start, end in whole if name == b"moov")
    films = [
        track
        for track in _inside(file, moov, b"trak")
        if any(_bytes(file, h)[8:12] == b"vide" for h in _inside(file, track, b"mdia", b"hdlr"))
    ]
    if len(films) != 1:
        raise FileError(f"there has to be one film in the file, and there are {len(films)}")

    def of_the_film(*names: bytes) -> bytes:
        return _bytes(file, _inside(file, films[0], *names)[0], 8 * 1024 * 1024)

    head, clock = _bytes(file, _inside(file, moov, b"mvhd")[0]), of_the_film(b"mdia", b"mdhd")
    pictures = of_the_film(b"mdia", b"minf", b"stbl", b"stts")
    shown = sum(many * long for many, long in struct.iter_unpack(">II", pictures[8 : len(pictures) // 8 * 8]))
    # Three places say how long it is. A file that is not honest says something else in one, so the longest counts.
    seconds = max(_seconds(head), _seconds(clock), shown / _clock(clock)[0])
    width, height = struct.unpack_from(">HH", of_the_film(b"mdia", b"minf", b"stbl", b"stsd"), 40)
    track = of_the_film(b"tkhd")
    (turned,) = struct.unpack_from(">i", track, 56 if track[0] else 44)
    if turned:  # a phone held upright films lying down and writes "turn me"
        width, height = height, width
    if not 0 < width <= _SIDE_MOST or not 0 < height <= _SIDE_MOST:
        raise ValueError("no picture in it")
    told = _bytes(file, moov, 64 * 1024 * 1024)
    return width, height, round(seconds), any(p in told for p in _PLACES)


def _clock(head: bytes) -> tuple[int, int]:
    """Ticks a second and the length in ticks, which stand at the same place in two boxes."""
    scale, long = struct.unpack_from(">IQ", head, 20) if head[0] else struct.unpack_from(">II", head, 12)
    if not scale:
        raise ValueError("a clock that stands still")
    return scale, long


def _seconds(head: bytes) -> float:
    scale, long = _clock(head)
    return 0 if long in {0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF} else float(long / scale)  # "unknown"
