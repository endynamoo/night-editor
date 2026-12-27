"""The desk: where a proof lies until the editor says yes.

The question is asked by a program of its own (`night_editor.window`), for two reasons. A window wants the main
thread, which belongs to the server; and whatever goes wrong with a window then ends in a No here.
"""

from __future__ import annotations

import importlib.util
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from enum import Enum
from pathlib import Path
from typing import Final, Protocol

from night_editor.proof import Proof


class Answer(Enum):
    YES = "yes"
    NO = "no"
    DONE = "no answer needed"  # neither these words nor others: the comment is dealt with
    NOBODY = "nobody answered in time"
    ASLEEP = "the time ran out before a yes was possible"
    BROKEN = "the question could not be shown"


_WORDS: Final = {
    "yes": Answer.YES,
    "no": Answer.NO,
    "done": Answer.DONE,
    "nobody": Answer.NOBODY,
    "asleep": Answer.ASLEEP,
}


class Desk(Protocol):
    def ask(self, proof: Proof, check: Callable[[], None]) -> Answer:
        """Shows the proof and waits. `check` raises when nobody waits for the answer any more."""


def can_draw() -> bool:
    """Whether this Python can open windows at all. Those of Homebrew and of many Linux systems come without tkinter."""
    return importlib.util.find_spec("_tkinter") is not None


# All the window's program gets of our surroundings: what a system needs to open a window, and nothing that names a
# file to be run. Tcl, Tk, Python and the loader of shared libraries all have variables that do.
_NEEDED: Final = frozenset(
    [
        "SYSTEMROOT",
        "WINDIR",
        "SYSTEMDRIVE",
        "TEMP",
        "TMP",
        "TMPDIR",
        "USERPROFILE",
        "LOCALAPPDATA",
        "APPDATA",
        "HOME",
        "USER",
        "LOGNAME",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "TZ",
        "DISPLAY",
        "WAYLAND_DISPLAY",
        "XAUTHORITY",
        "XDG_RUNTIME_DIR",
        "DBUS_SESSION_BUS_ADDRESS",
        "__CF_USER_TEXT_ENCODING",
    ]
)


def _environment() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k.upper() in _NEEDED}


class WindowDesk:
    """Asks in a window on this computer's screen. There is no setting that turns the question off."""

    def __init__(self, seconds: int = 180, command: list[str] | None = None) -> None:
        self._seconds = seconds
        # -I: the folder we were started in (the project an AI works in) is not searched for modules, PYTHON* variables
        # are not read, and tkinter does not run a `.Tk.py` out of the home folder, as it otherwise does.
        self._command = command or [sys.executable, "-I", "-m", "night_editor.window"]
        self._one_at_a_time = threading.Lock()

    def ask(self, proof: Proof, check: Callable[[], None]) -> Answer:
        with self._one_at_a_time:
            check()
            return self._ask(proof, check)

    def _ask(self, proof: Proof, check: Callable[[], None]) -> Answer:
        token = secrets.token_hex(16)
        letter = json.dumps({"token": token, "seconds": self._seconds, "proof": json.loads(proof.to_json())})
        try:
            window = subprocess.Popen(
                self._command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                env=_environment(),
                cwd=Path(sys.executable).parent,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError:
            return Answer.BROKEN
        try:
            said = self._wait(window, letter, check)
        finally:
            if window.poll() is None:
                window.kill()
                window.communicate()
        if said is None:
            return Answer.NOBODY
        return self._read(said, window.returncode, token, proof.fingerprint)

    def _wait(self, window: subprocess.Popen[str], letter: str, check: Callable[[], None]) -> str | None:
        # The window closes itself; this is for one that hangs.
        end = time.monotonic() + self._seconds + 15
        first: str | None = letter
        while time.monotonic() < end:
            try:
                out, _ = window.communicate(first, timeout=0.2)
            except subprocess.TimeoutExpired:
                first = None  # it was sent; `communicate` goes on where it was
                check()
            else:
                return out
        return None

    @staticmethod
    def _read(said: str, code: int, token: str, fingerprint: str) -> Answer:
        """Yes only if the window says so about this very question and this very proof."""
        try:
            data = json.loads(said)
            word, same = data["answer"], data["token"] == token and data["proof"] == fingerprint
        except (ValueError, KeyError, TypeError):
            return Answer.BROKEN
        if code != 0 or not same:
            return Answer.BROKEN
        return _WORDS.get(word, Answer.BROKEN)
