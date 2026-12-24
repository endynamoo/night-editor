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
    remark: str = ""  # what YouTube does with it, where that may surprise

    @property
    def size(self) -> str:
        return f"{self.width} \u00d7 {self.height}"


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


def drawn_anew(raw: bytes, *, short: bool, least: int = LEAST) -> Shot:
    """The picture in a file, upright, in plain colours, and no larger than YouTube keeps it. Of a Short's picture
    YouTube shows only the middle, so that is all we take: nobody should say yes to what will not be seen."""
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
    remark = ""
    if abs(plain.width / plain.height / (1 / _WIDE if short else _WIDE) - 1) > _CLOSE:
        remark = (
            "This is a Short: YouTube shows only the middle of the picture, 9:16. That is what you see here"
            if short
            else "The picture is not 16:9. YouTube puts black bars around it"
        )
        if short:
            plain = ImageOps.fit(plain, _middle(*plain.size))
    plain.thumbnail((SHORT, LONG) if plain.height > plain.width else (LONG, SHORT), Image.Resampling.LANCZOS)
    out = BytesIO()
    plain.save(out, "JPEG", quality=_QUALITY)
    return Shot(out.getvalue(), plain.width, plain.height, remark)


def _middle(width: int, height: int) -> tuple[int, int]:
    """The largest 9:16 there is in a picture."""
    return (round(height / _WIDE), height) if width / height > 1 / _WIDE else (width, round(width * _WIDE))
