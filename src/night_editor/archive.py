"""The archive: how a thing was before each change, so that every change can be taken back."""

from __future__ import annotations

import json
import os
import re
import secrets
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_ID = re.compile(r"\d{8}-\d{6}-[0-9a-f]{6}")


@dataclass(frozen=True, slots=True)
class Cutting:
    """One change: which video, its text before, its text after."""

    id: str
    at: str
    video_id: str
    before: dict[str, Any]
    after: dict[str, Any]


class Archive:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)

    def keep(
        self, video_id: str, before: dict[str, Any], after: dict[str, Any], picture: bytes | None = None
    ) -> Cutting:
        """On the disk, whole, before anything is changed on the channel. `picture`: the one from before."""
        now = datetime.now(UTC)
        cutting = Cutting(
            id=f"{now:%Y%m%d-%H%M%S}-{secrets.token_hex(3)}",
            at=now.isoformat(timespec="seconds"),
            video_id=video_id,
            before=before,
            after=after,
        )
        if picture is not None:
            self._write(f"{cutting.id}.jpg", picture)
        self._write(f"{cutting.id}.json", json.dumps(asdict(cutting), ensure_ascii=False, indent=2).encode())
        return cutting

    def _write(self, name: str, data: bytes) -> None:
        half = self.folder / f"{name}.part"
        with half.open("xb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        half.replace(self.folder / name)

    def picture(self, cutting: Cutting) -> bytes | None:
        path = self.folder / f"{cutting.id}.jpg"
        return path.read_bytes() if path.exists() else None

    def get(self, cutting_id: str) -> Cutting | None:
        if not _ID.fullmatch(cutting_id):  # it comes from the model, and it becomes a path
            return None
        path = self.folder / f"{cutting_id}.json"
        return Cutting(**json.loads(path.read_text(encoding="utf-8"))) if path.exists() else None
