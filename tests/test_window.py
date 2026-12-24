"""The real window on a real screen (`pytest -m window`). Nobody presses anything: the tests do."""

from __future__ import annotations

import os
import tkinter as tk
from collections.abc import Callable, Iterator

import pytest

from night_editor.cli import DEMO
from night_editor.look import DAY, NIGHT
from night_editor.proof import Change, Proof
from night_editor.window import SLEEP_MS, Window

pytestmark = pytest.mark.window

LINES = [f"Line {i}" for i in range(200)]
FAR = Proof("Change?", "T", "u", (Change("Description", "\n".join(LINES), "\n".join([*LINES[:-1], "The very last"])),))
SPREAD = Proof("Change?", "T", "u", (Change("Description", "\n".join(LINES), "\n".join(f"{x}!" for x in LINES)),))
TAGS = "\n".join(f"tag number {i}" for i in range(30))
FEW = "\n".join(f"tag number {i}" for i in range(9))


@pytest.fixture
def opened() -> Iterator[Callable[[Proof], Window]]:
    windows: list[Window] = []

    def show(proof: Proof) -> Window:
        try:
            windows.append(Window(proof, 60, NIGHT if len(windows) % 2 else DAY))
        except tk.TclError as error:
            if "CI" in os.environ:
                raise
            pytest.skip(f"no screen here: {error}")
        return windows[-1]

    yield show
    for w in windows:
        if w.said == "nobody":
            w._answer("no")


def wait(window: Window, ms: int) -> None:
    done = tk.BooleanVar(window.root, value=False)
    window.root.after(ms, lambda: done.set(True))
    window.root.wait_variable(done)


def test_yes_sleeps_first_and_no_has_the_focus(opened: Callable[[Proof], Window]) -> None:
    w = opened(DEMO)
    w._yes.press()
    assert not w._yes.awake
    assert w.said == "nobody"
    wait(w, SLEEP_MS + 200)
    assert w._yes.awake
    w._yes.press()
    assert w.said == "yes"


@pytest.mark.parametrize("key", ["<Return>", "<Escape>"])
def test_the_keys_that_are_pressed_without_thinking_are_no(opened: Callable[[Proof], Window], key: str) -> None:
    w = opened(DEMO)
    wait(w, SLEEP_MS + 200)
    w._yes.focus_force()
    w.root.update()
    w.root.event_generate(key)
    w.said = w.said if w.said != "nobody" else "nothing came of it"
    assert w.said == "no"


def test_yes_waits_until_every_change_was_on_the_screen(opened: Callable[[Proof], Window]) -> None:
    w = opened(SPREAD)
    wait(w, SLEEP_MS + 200)
    assert not w._yes.awake
    assert w._hint.startswith("Scroll")
    w._yes.press()
    assert w.said == "nobody"
    for column in (w._columns[0],):
        while float(column.yview()[1]) < 1:
            column.yview_scroll(5, "units")
            wait(w, 10)
    wait(w, 100)
    assert w._yes.awake


def test_jumping_to_the_end_is_not_seeing(opened: Callable[[Proof], Window]) -> None:
    w = opened(SPREAD)
    w._columns[0].yview_moveto(1)
    wait(w, SLEEP_MS + 200)
    assert not w._yes.awake


def test_what_is_folded_away_does_not_have_to_be_seen(opened: Callable[[Proof], Window]) -> None:
    w = opened(FAR)
    wait(w, SLEEP_MS + 200)
    assert w._yes.awake


def test_everything_is_there_with_many_tags_too(opened: Callable[[Proof], Window]) -> None:
    more = Change("Tags", TAGS, TAGS + "\nthe new one")
    w = opened(Proof(DEMO.question, DEMO.target, DEMO.url, (*DEMO.changes[:2], more), DEMO.reason))
    wait(w, SLEEP_MS + 200)
    assert all(s.winfo_height() >= s.winfo_reqheight() for s in w._firm)


def test_on_a_screen_that_is_too_small_nobody_can_say_yes(
    opened: Callable[[Proof], Window], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tk.Tk, "winfo_screenheight", lambda _: 420)
    w = opened(DEMO)
    wait(w, SLEEP_MS + 200)
    assert not w._yes.awake
    assert "larger" in w._hint
    w.root.geometry("1400x1300")
    wait(w, 300)
    assert w._yes.awake


def test_in_a_narrow_window_titles_and_tags_break_and_stay_whole(opened: Callable[[Proof], Window]) -> None:
    title = Change("Title", "A rather long title " * 4, "Another rather long title " * 3)
    w = opened(Proof("Change?", "T", "u", (title, Change("Tags", FEW, FEW + "\nnew")), "why"))
    wide = [s.winfo_reqheight() for s in w._firm]
    w.root.minsize(300, 200)
    w.root.geometry("760x1200")
    wait(w, 300)
    narrow = [s.winfo_reqheight() for s in w._firm]
    assert all(n > m for n, m in zip(narrow, wide, strict=True))
    assert all(s.winfo_height() >= s.winfo_reqheight() for s in w._firm)
