from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from night_editor.archive import Archive
from night_editor.editor import Editor
from night_editor.ledger import Ledger
from night_editor.letters import Letters
from night_editor.youtube import YouTube
from tests.fakes import FakeDesk, FakeYouTube


@dataclass
class Office:
    """Everything of one editor, with a made-up YouTube behind it."""

    site: FakeYouTube
    desk: FakeDesk
    ledger: Ledger
    editor: Editor
    waited: list[float]

    @property
    def events(self) -> list[str]:
        return [e.event for e in self.ledger]


@pytest.fixture
def office(tmp_path: Path) -> Office:
    waited: list[float] = []
    site, desk, ledger = FakeYouTube(), FakeDesk(), Ledger(tmp_path / "ledger.jsonl")
    editor = Editor(
        YouTube(site, site, site.look),
        desk,
        ledger,
        Archive(tmp_path / "archive"),
        Letters(tmp_path / "letters.db"),
        3,
        waited.append,
    )
    return Office(site, desk, ledger, editor, waited)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
