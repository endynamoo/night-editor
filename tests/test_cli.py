"""The commands for the person, and the server as the program it is."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from mcp import Client, StdioServerParameters
from mcp.client.stdio import stdio_client

from night_editor import cli
from night_editor.ledger import Ledger
from night_editor.settings import Places


@pytest.fixture
def places(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Places:
    mine = Places(tmp_path / "config.toml", tmp_path / "ledger.jsonl", tmp_path / "archive", tmp_path / "letters.db")
    monkeypatch.setattr(Places, "of_this_user", classmethod(lambda cls: mine))
    return mine


def test_setup_says_what_to_do(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["setup"]) == 0
    assert "Personal mode" in capsys.readouterr().out


def test_login_without_a_file_says_what_is_missing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    store = type("Empty", (), {"__module__": "keyring.backends.macOS", "get_password": lambda *_: None})()
    monkeypatch.setattr("keyring.get_keyring", lambda: store)
    assert cli.main(["login"]) == 2
    assert "night-editor setup" in capsys.readouterr().err


def test_a_python_without_windows_is_said(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """Homebrew's Python, for one. Found by the first run on GitHub: there every question would have ended in a No."""
    monkeypatch.setattr("importlib.util.find_spec", lambda _: None)
    assert cli.main(["demo"]) == 2
    assert "--managed-python" in capsys.readouterr().err


def test_the_log_for_the_person(places: Places, capsys: pytest.CaptureFixture[str]) -> None:
    Ledger(places.ledger).append("answered", tool="video_edit", video="aaaaaaaaaaa", answer="no")
    assert cli.main(["log"]) == 0
    out = capsys.readouterr().out
    assert "video_edit aaaaaaaaaaa no" in out
    assert "1 entries" in out


def test_a_broken_log_and_bad_settings_are_said_in_one_line(places: Places, capsys: pytest.CaptureFixture[str]) -> None:
    places.ledger.write_text("nonsense\n", encoding="utf-8")
    assert cli.main(["log"]) == 2
    assert capsys.readouterr().err.startswith("night-editor: line 1 of")
    places.config.write_text("yes_to_all = true\n", encoding="utf-8")
    assert cli.main(["serve"]) == 2
    assert "there is no setting 'yes_to_all'" in capsys.readouterr().err


@pytest.mark.anyio
async def test_the_server_as_a_program_of_its_own(tmp_path: Path) -> None:
    """Over standard input and output, as an MCP client starts it."""
    code = (
        "from pathlib import Path\n"
        "from tests.fakes import FakeDesk, FakeYouTube\n"
        "from night_editor.archive import Archive\nfrom night_editor.editor import Editor\n"
        "from night_editor.ledger import Ledger\nfrom night_editor.letters import Letters\nfrom night_editor.server import build\nfrom night_editor.youtube import YouTube\n"
        f"home = Path({str(tmp_path)!r})\nsite = FakeYouTube()\n"
        "build(Editor(YouTube(site, site), FakeDesk(), Ledger(home / 'l'), Archive(home / 'a'), Letters(home / 'c'), 9)).run()\n"
    )
    server = StdioServerParameters(command=sys.executable, args=["-c", code], cwd=Path(__file__).parent.parent)
    async with Client(stdio_client(server)) as client:
        assert "only the user can say yes" in (client.instructions or "")
        channel = await client.call_tool("channel", {})
        assert channel.structured_content and channel.structured_content["title"] == "A small channel"
