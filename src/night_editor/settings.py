"""Where things lie, and the two numbers the user may choose. No tool can write any of it."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from platformdirs import user_config_path, user_data_path

from night_editor.errors import NightEditorError

APP = "night-editor"


class BadSettings(NightEditorError):
    """config.toml says something that cannot be meant."""


@dataclass(frozen=True, slots=True)
class Settings:
    changes_a_day: int = 20
    answer_seconds: int = 180


@dataclass(frozen=True, slots=True)
class Places:
    config: Path
    ledger: Path
    archive: Path
    letters: Path

    @classmethod
    def of_this_user(cls) -> Places:
        data = user_data_path(APP, appauthor=False)
        config = user_config_path(APP, appauthor=False) / "config.toml"
        return cls(config, data / "ledger.jsonl", data / "archive", data / "letters.db")


_LIMITS = {"changes_a_day": (0, 200), "answer_seconds": (15, 900)}


def load(path: Path) -> Settings:
    if not path.exists():
        return Settings()
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise BadSettings(f"{path} cannot be read: {error}") from error
    for name, value in raw.items():
        if name not in _LIMITS:
            raise BadSettings(f"{path}: there is no setting {name!r}; there are {', '.join(_LIMITS)}")
        least, most = _LIMITS[name]
        if type(value) is not int or not least <= value <= most:
            raise BadSettings(f"{path}: {name} is a whole number from {least} to {most}")
    return Settings(**raw)
