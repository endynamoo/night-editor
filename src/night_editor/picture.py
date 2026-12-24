"""Pictures from this computer, drawn anew before anybody sees them.

What is shown and sent is never the file itself. A file can carry more than its picture: where a photo was taken, who
made it, an older version, a whole archive behind the last pixel.
"""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Final

from PIL import Image, ImageOps

from night_editor.errors import NightEditorError

KINDS: Final = ("PNG", "JPEG", "WEBP")
FILE_MOST: Final = 50 * 1024 * 1024
PIXELS_MOST: Final = 50_000_000  # a small file can unfold into gigabytes
LONG, SHORT = 3840, 2160  # the largest YouTube keeps
LEAST: Final = 640  # it asks for as much
_QUALITY: Final = 92
_WIDE: Final = 16 / 9
_CLOSE: Final = 0.02


class PictureError(NightEditorError):
    """No picture that can be used. The text tells the model why."""


@dataclass(frozen=True, slots=True)
class Shot:
    """A picture as it is sent: a JPEG with nothing in it but the picture."""

    data: bytes
    width: int
    height: int

    @property
    def size(self) -> str:
        return f"{self.width} \u00d7 {self.height}"

    @property
    def remark(self) -> str:
        """What YouTube does with a picture of another shape."""
        shape = max(self.width, self.height) / min(self.width, self.height)
        if abs(shape - _WIDE) > _WIDE * _CLOSE:
            return "The picture is not 16:9. YouTube puts black bars around it, and of a Short's it cuts off the edges"
        return "The picture is upright. That fits a Short; any other video gets black bars" if self.upright else ""

    @property
    def upright(self) -> bool:
        return self.height > self.width


def read(file: str) -> bytes:
    """Only a file on this computer. Whoever opens one on another computer tells it who they are, on Windows with a hash
    of their password."""
    path = Path(file)
    if not path.is_absolute() or file.startswith("//") or path.drive.startswith("\\\\"):
        raise PictureError("`file` has to be the whole path of a picture on this computer")
    try:
        if not path.is_file():
            raise PictureError(f"there is no file {path.name} there")
        with path.open("rb") as opened:
            raw = opened.read(FILE_MOST + 1)
    except OSError:
        raise PictureError(f"{path.name} cannot be read") from None
    if len(raw) > FILE_MOST:
        raise PictureError(f"{path.name} is larger than {FILE_MOST // 1024 // 1024} MB")
    return raw


def drawn_anew(raw: bytes, least: int = LEAST) -> Shot:
    """The picture in a file, upright, in plain colours, and no larger than YouTube keeps it."""
    try:
        with Image.open(BytesIO(raw), formats=KINDS) as image:
            if image.width * image.height > PIXELS_MOST:
                raise PictureError(f"the picture has more than {PIXELS_MOST:,} pixels")
            upright = ImageOps.exif_transpose(image).convert("RGBA")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise PictureError("that is not a PNG, JPEG or WebP picture") from None
    if max(upright.size) < least:
        raise PictureError(
            f"the picture is only {upright.width} \u00d7 {upright.height}; YouTube wants {least} or more"
        )
    plain = Image.new("RGB", upright.size)
    plain.paste(upright, mask=upright.getchannel("A"))
    plain.thumbnail((LONG, SHORT) if plain.width >= plain.height else (SHORT, LONG), Image.Resampling.LANCZOS)
    out = BytesIO()
    plain.save(out, "JPEG", quality=_QUALITY)
    return Shot(out.getvalue(), plain.width, plain.height)
