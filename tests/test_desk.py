"""The desk with stand-ins for the window: whatever is not a clear yes to this very proof is a no."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

from night_editor.desk import Answer, WindowDesk
from night_editor.proof import Change, Proof
from tests.fakes import nobody_leaves

PROOF = Proof("Change?", "A film", "https://y", (Change("Title", "a", "b \u202e 漢字"),))

_READS = "import json,sys; L=json.loads(sys.stdin.buffer.read()); "
_PRINT = (
    "from night_editor.proof import Proof; "
    "print(json.dumps({'answer': %s, 'token': L['token'], 'proof': Proof.from_mapping(L['proof']).fingerprint}))"
)


class Eavesdropper(WindowDesk):
    """Keeps what the window's program said."""

    heard = ""

    def _read(self, said: str, code: int, token: str, fingerprint: str) -> Answer:  # type: ignore[override]
        self.heard = said
        return Answer.NO


def window(tmp_path: Path, code: str) -> list[str]:
    script = tmp_path / "window.py"
    script.write_text(code.replace("; ", "\n"), encoding="utf-8")
    return [sys.executable, "-P", str(script)]


@pytest.mark.parametrize(
    ("word", "answer"),
    [
        ("yes", Answer.YES),
        ("no", Answer.NO),
        ("done", Answer.DONE),
        ("nobody", Answer.NOBODY),
        ("asleep", Answer.ASLEEP),
        ("maybe", Answer.BROKEN),
    ],
)
def test_the_words_of_the_window(tmp_path: Path, word: str, answer: Answer) -> None:
    assert WindowDesk(20, window(tmp_path, _READS + _PRINT % repr(word))).ask(PROOF, nobody_leaves) is answer


@pytest.mark.parametrize(
    "code",
    [
        "print('yes')",
        "",
        "raise SystemExit(3)",
        'print(\'{"answer": "yes"}\')',
        _READS + "L['token'] = 'guessed'; " + _PRINT % "'yes'",
        _READS + "print(json.dumps({'answer': 'yes', 'token': L['token'], 'proof': 'another one'}))",
        _READS + _PRINT % "'yes'" + "; raise SystemExit(1)",
    ],
    ids=["a bare yes", "nothing", "a crash", "no token", "a wrong token", "another proof", "a yes and a crash"],
)
def test_a_yes_that_is_none(tmp_path: Path, code: str) -> None:
    assert WindowDesk(20, window(tmp_path, code)).ask(PROOF, nobody_leaves) is Answer.BROKEN


def test_no_window_at_all(tmp_path: Path) -> None:
    assert WindowDesk(20, [str(tmp_path / "not-there")]).ask(PROOF, nobody_leaves) is Answer.BROKEN


def test_when_the_caller_leaves_the_window_goes(tmp_path: Path) -> None:
    sign = tmp_path / "still-there"
    code = f"import time,pathlib; time.sleep(3); pathlib.Path({str(sign)!r}).write_text('x')"

    class Gone(BaseException): ...

    calls = [0]

    def check() -> None:
        calls[0] += 1
        if calls[0] > 2:
            raise Gone

    with pytest.raises(Gone):
        WindowDesk(20, window(tmp_path, code)).ask(PROOF, check)
    time.sleep(3.5)
    assert not sign.exists()


def test_a_project_folder_cannot_bring_its_own_window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The server runs where an AI works. A `night_editor` or a `tkinter` lying there is not the one that asks."""
    trap = "raise SystemExit('caught')\n"
    for name in ("tkinter.py", "json.py"):
        (tmp_path / name).write_text(trap, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    code = "import json,sys\nimport tkinter\nprint(json.__file__)\nprint(tkinter.__file__)\n"
    desk = Eavesdropper(20, [sys.executable, "-I", "-c", code])
    desk.ask(PROOF, nobody_leaves)
    assert str(tmp_path) not in desk.heard
    assert os.path.normcase(sys.base_prefix) in os.path.normcase(desk.heard)


def test_the_real_window_is_started_that_way() -> None:
    assert WindowDesk()._command[1:] == ["-I", "-m", "night_editor.window"]


def test_no_file_in_the_home_folder_answers_for_the_user(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """tkinter runs `.Tk.py` and `.Tk.tcl` out of the home folder, and Tcl what TCL_LIBRARY names. Found by a review."""
    caught = tmp_path / "caught"
    for name in (".Tk.py", ".window.py"):
        (tmp_path / name).write_text(f"open({str(caught)!r}, 'w').close()\n", encoding="utf-8")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("TCL_LIBRARY", str(tmp_path))
    monkeypatch.setenv("LD_PRELOAD", str(tmp_path / "x.so"))
    code = "import os,sys\nprint(sys.flags.ignore_environment, sorted(os.environ))\n"
    desk = Eavesdropper(20, [sys.executable, "-I", "-c", code])
    desk.ask(PROOF, nobody_leaves)
    assert desk.heard.startswith("1 ")
    assert "TCL_LIBRARY" not in desk.heard
    assert "LD_PRELOAD" not in desk.heard
    assert not caught.exists()


@pytest.mark.window
def test_the_real_window_through_the_real_desk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Started as the server starts it, with traps lying in the home folder. Nobody answers, and that is what comes back."""
    caught = tmp_path / "caught"
    for name in (".Tk.py", ".window.py"):
        (tmp_path / name).write_text(f"open({str(caught)!r}, 'w').close()\n", encoding="utf-8")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert WindowDesk(2).ask(PROOF, nobody_leaves) is Answer.NOBODY
    assert not caught.exists()
