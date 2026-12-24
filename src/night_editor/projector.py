"""Draws a video small and without sound, picture by picture, for the window that asks.

A program of its own. Reading a video takes a lot of code, and the file may have been made by anybody. Here it finds no
permission, and no answer it could give: all that leaves this program are the colours of so many points.

In: one line of JSON, then one line for each jump: "<number> <seconds>". Out: pictures, each with the number of the jump
it belongs to and its time.
"""

from __future__ import annotations

import json
import os
import struct
import sys
import threading
from collections.abc import Iterator
from typing import TYPE_CHECKING, BinaryIO, Final

if TYPE_CHECKING:
    import av

PICTURES: Final = 15  # a second
HEAD: Final = struct.Struct(">Id")


class Jumps:
    """The last place somebody wanted to see."""

    def __init__(self, lines: BinaryIO) -> None:
        self.number, self.to = 0, 0.0
        self._lines = lines
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        for line in self._lines:
            number, to = line.split()
            self.to = float(to)
            self.number = int(number)  # last: whoever sees it finds the place as well


def pictures(file: BinaryIO, width: int, height: int, jumps: Jumps) -> Iterator[tuple[int, float, bytes]]:
    """Over and over, until nobody looks any more. The format is given, so that nothing in the file chooses one."""
    import av  # noqa: PLC0415  (here, so that the window, which knows this module too, never has it)

    with av.open(file, "r", format="mov") as film:
        stream = film.streams.video[0]
        stream.codec_context.thread_type = "AUTO"
        number, start = 0, 0.0
        while True:
            film.seek(int(start * av.time_base))
            due, drawn = start, 0
            for frame in film.decode(stream):
                if jumps.number != number:
                    break
                if frame.time is None or frame.time < due:
                    continue
                due = max(due + 1 / PICTURES, frame.time)
                drawn += 1
                yield number, frame.time, _drawn(frame, width, height)
            if jumps.number != number:
                number, start = jumps.number, jumps.to
            elif not drawn and not start:
                return
            else:
                start = 0.0


def _drawn(frame: av.VideoFrame, width: int, height: int) -> bytes:
    lying = frame.rotation % 180 != 0
    image = frame.to_image(width=height if lying else width, height=width if lying else height)
    return (image.rotate(frame.rotation, expand=True) if frame.rotation else image).tobytes()


def main() -> int:
    letter = json.loads(sys.stdin.buffer.readline())
    out = sys.stdout.buffer
    try:
        with open(letter["file"], "rb") as file:  # noqa: PTH123
            for number, at, picture in pictures(file, letter["width"], letter["height"], Jumps(sys.stdin.buffer)):
                out.write(HEAD.pack(number, at) + picture)
                out.flush()
    except Exception:
        return 1  # nobody looks any more, or it is no video this can read, in whatever way
    return 0


if __name__ == "__main__":
    os._exit(main())  # the thread that waits for the next line would hold up an ordinary end
