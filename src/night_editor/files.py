"""Files of this computer. The model names them, so it is looked at closely which ones."""

from __future__ import annotations

from pathlib import Path

from night_editor.errors import NightEditorError


class FileError(NightEditorError):
    """No file that can be used. The text tells the model why."""


def local(file: str) -> Path:
    """Only a file on this computer. Whoever opens one on another computer tells it who they are, on Windows with a hash
    of their password."""
    path = Path(file)
    if not path.is_absolute() or file.startswith("//") or path.drive.startswith("\\\\"):
        raise FileError("`file` has to be the whole path of a file on this computer")
    try:
        if not path.is_file():
            raise FileError(f"there is no file {path.name} there")
    except OSError:
        raise FileError(f"{path.name} cannot be read") from None
    return path
