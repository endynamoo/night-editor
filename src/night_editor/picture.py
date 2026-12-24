"""Pictures from this computer, drawn anew before anybody sees them.

What is shown and sent is never the file itself. A file can carry more than its picture: where a photo was taken, who
made it, an older version, a whole archive behind the last pixel.
"""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from typing import Final

from PIL import Image, ImageOps

from night_editor.files import FileError, local

KINDS: Final = ("PNG", "JPEG", "WEBP")
FILE_MOST: Final = 50 * 1024 * 1024
PIXELS_MOST: Final = 50_000_000  # a small file can unfold into gigabytes
LONG, SHORT = 3840, 2160  # the largest YouTube keeps
LEAST: Final = 640  # it asks for as much
_SCANS_MOST: Final = 100  # a camera draws a JPEG in one to ten; each costs time, and hardly any room in the file
_QUALITY: Final = 92
_WIDE: Final = 16 / 9
_CLOSE: Final = 0.02


class PictureError(FileError):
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
    path = local(file)
    try:
        with path.open("rb") as opened:
            raw = opened.read(FILE_MOST + 1)
    except OSError:
        raise PictureError(f"{path.name} cannot be read") from None
    if len(raw) > FILE_MOST:
        raise PictureError(f"{path.name} is larger than {FILE_MOST // 1024 // 1024} MB")
    return raw


def unfolded(raw: bytes, least: int = LEAST) -> Image.Image:
    """The picture in a file, upright and in plain colours. The part that takes long, whatever it is for."""
    if raw.count(b"\xff\xda") > _SCANS_MOST:
        raise PictureError("the picture is drawn in too many layers")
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
    return plain


def drawn_anew(plain: Image.Image, *, short: bool) -> Shot:
    """As it is shown and sent: no larger than YouTube keeps it. Of a Short's picture YouTube shows only the middle, so
    that is all we take: nobody should say yes to what will not be seen."""
    remark = ""
    if abs(plain.width / plain.height / (1 / _WIDE if short else _WIDE) - 1) > _CLOSE:
        remark = (
            "This is a Short: YouTube shows only the middle of the picture, 9:16. That is what you see here"
            if short
            else "The picture is not 16:9. YouTube puts black bars around it"
        )
        if short:
            plain = ImageOps.fit(plain, _middle(*plain.size))
    kept = plain.copy()
    kept.thumbnail((SHORT, LONG) if kept.height > kept.width else (LONG, SHORT), Image.Resampling.LANCZOS)
    out = BytesIO()
    kept.save(out, "JPEG", quality=_QUALITY)
    return Shot(out.getvalue(), kept.width, kept.height, remark)


def _middle(width: int, height: int) -> tuple[int, int]:
    """The largest 9:16 there is in a picture."""
    return (round(height / _WIDE), height) if width / height > 1 / _WIDE else (width, round(width * _WIDE))
