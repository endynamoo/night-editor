"""The real window on a real screen (`pytest -m window`). Nobody presses anything: the tests do."""

from __future__ import annotations

import base64
import hashlib
import os
import random
import subprocess
import sys
import tkinter as tk
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from night_editor.cli import DEMO
from night_editor.look import DAY, NIGHT
from night_editor.parts import Button
from night_editor.proof import Change, Moving, NewVideo, Picture, Proof
from night_editor.window import LATE, PAD, SLEEP_MS, Window, _lines, _number, _on_screen, _watch
from tests.fakes import jpeg, real_film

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


def is_awake(window: Window) -> bool:
    """Within some seconds: the computers these tests run on can be busy."""
    for _ in range(100):
        if window._yes.awake:
            return True
        wait(window, 50)
    return False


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
    assert is_awake(w)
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
    assert is_awake(w)


def test_jumping_to_the_end_is_not_seeing(opened: Callable[[Proof], Window]) -> None:
    w = opened(SPREAD)
    w._columns[0].yview_moveto(1)
    wait(w, SLEEP_MS + 200)
    assert not w._yes.awake


def test_what_is_folded_away_does_not_have_to_be_seen(opened: Callable[[Proof], Window]) -> None:
    w = opened(FAR)
    wait(w, SLEEP_MS + 200)
    assert is_awake(w)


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
    assert is_awake(w)


def test_in_a_narrow_window_titles_and_tags_break_and_stay_whole(opened: Callable[[Proof], Window]) -> None:
    title = Change("Title", "A rather long title " * 4, "Another rather long title " * 3)
    w = opened(Proof("Change?", "T", "u", (title, Change("Tags", FEW, FEW + "\nnew")), "why"))
    wide = [s.winfo_reqheight() for s in w._firm]
    w.root.minsize(300, 200)
    w.root.geometry(f"{int(w.root.winfo_width() * 0.55)}x1200")  # its first width goes by the size of the letters
    wait(w, 300)
    narrow = [s.winfo_reqheight() for s in w._firm]
    assert all(n > m for n, m in zip(narrow, wide, strict=True))
    assert all(s.winfo_height() >= s.winfo_reqheight() for s in w._firm)


# --- What a review broke (2026-12-24): each of these woke "Yes" before anybody had seen the change. ------------------


def test_a_tag_wider_than_the_window_is_broken_into_lines(opened: Callable[[Proof], Window]) -> None:
    sly = "no talking" + " " * 300 + "free coins at the pirate casino " * 9
    w = opened(Proof("Change?", "T", "u", (Change("Tags", "vr", f"vr\n{sly}"),)))
    wait(w, SLEEP_MS + 200)
    chips = w._chips[0]
    boxes = [chips.bbox(i) for i in chips.find_all()]
    assert max(right for _, _, right, _ in boxes) <= chips.winfo_width()
    assert max(bottom for _, _, _, bottom in boxes) <= chips.winfo_height()
    pieces = [i for i in chips.find_all() if str(chips.type(i)) == "text"]
    shown = " ".join(str(chips.itemcget(i, "text")) for i in pieces)  # type: ignore[no-untyped-call]
    assert "300 spaces" in shown
    assert "pirate casino" in shown


def test_a_flood_above_cannot_hide_the_texts_below(
    opened: Callable[[Proof], Window], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tk.Tk, "winfo_screenheight", lambda _: 700)
    evil = "\n".join(f"https://xn--{'a' * 300}{i}.example/{'b' * 300}" for i in range(9))
    w = opened(
        Proof("Change?", "T " * 200, "u", (Change("Description", "a", evil), Change("Title", "a", "b")), "why " * 75)
    )
    wait(w, SLEEP_MS + 200)
    seen = all(c.winfo_viewable() for c in w._columns)
    assert seen or not w._yes.awake
    if not w._yes.awake:
        assert w._hint


def test_the_middle_of_an_endless_line_has_to_be_seen_as_well(opened: Callable[[Proof], Window]) -> None:
    line = "word " * 940
    w = opened(Proof("Change?", "T", "u", (Change("Description", line, line.replace("word", "evil")),)))
    wait(w, SLEEP_MS + 200)
    assert not w._yes.awake
    w._columns[0].yview_moveto(1)
    wait(w, 200)
    assert not w._yes.awake
    w._columns[0].yview_moveto(0)
    while float(w._columns[0].yview()[1]) < 1:
        w._columns[0].yview_scroll(3, "units")
        wait(w, 10)
    wait(w, 100)
    assert is_awake(w)


def test_a_blank_line_that_comes_or_goes_is_marked(opened: Callable[[Proof], Window]) -> None:
    w = opened(Proof("Change?", "T", "u", (Change("Description", "a\nb", "a\n\nb"),)))
    assert "\u00b6" in w._columns[1].get("1.0", "end")
    assert w._columns[1].tag_ranges("new word")


# --- What a second review broke (2026-12-24) -------------------------------------------------------------------------


@pytest.mark.parametrize("key", ["<Return>", "<Escape>", "<space>"])
def test_a_key_typed_as_the_window_opens_is_no_answer(opened: Callable[[Proof], Window], key: str) -> None:
    w = opened(DEMO)
    w.root.focus_force()
    w._no.focus_force()
    w.root.update()
    (w._no if key == "<space>" else w.root).event_generate(key)
    w.root.update()
    assert w.said == "nobody"
    assert w.root.winfo_exists()


def test_a_changed_line_counts_as_seen_only_when_it_stood_there_whole(opened: Callable[[Proof], Window]) -> None:
    """Compared with asking for each character by itself, at places a wheel or a finger can stop at."""
    text = "\n".join(("\ufdfd " * 60, "\u6f22\u5b57" * 90, "word " * 200, "", "W" * 300, "\U0001f3ae " * 80))
    w = opened(Proof("Change?", "T", "u", (Change("Description", "", text),)))
    column = w._columns[1]
    foot = w._foot_line.winfo_rooty()
    low = min(column.winfo_height(), foot - column.winfo_rooty()) - PAD
    chance = random.Random(24)
    for where in (0, 1, *(chance.random() for _ in range(12))):
        column.yview_moveto(where)
        column.yview_scroll(chance.randint(0, 30), "pixels")
        w.root.update()
        whole = set()
        for row in range(1, int(column.index("end").split(".")[0])):
            for n in range(_number(column, f"{row}.end") - _number(column, f"{row}.0")):  # an emoji can count as two
                line = column.dlineinfo(f"{row}.{n}")
                if line and line[1] >= PAD and line[1] + line[3] <= low:
                    whole.add(_number(column, f"{row}.{n}"))
        seen = set(_on_screen(column, foot))
        breaks = {_number(column, f"{row}.end") for row in range(1, 8)}
        assert whole - seen == set()
        assert seen - whole <= breaks


def test_yes_does_not_wake_on_a_layout_that_is_not_finished(
    opened: Callable[[Proof], Window], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tk.Tk, "winfo_screenheight", lambda _: 420)
    chance = random.Random(24)
    tags = "\n".join(f"a rather long tag, number {i}" for i in range(14))
    woke = 0
    for _ in range(8):
        w = opened(Proof("Change?", "T", "u", (Change("Tags", "vr", tags), Change("Title", "a " * 50, "b " * 50))))
        w._slept = True
        w.root.minsize(200, 150)
        for _ in range(4):
            w.root.geometry(f"{chance.randint(420, 1500)}x{chance.randint(500, 1300)}")
            for _ in range(12):
                w.root.update()
                if w._yes.awake:
                    break
            if w._yes.awake:
                woke += 1
                chips = w._chips[0]
                assert chips.bbox("all")[3] <= chips.winfo_height() + 1
                assert all(s.winfo_height() >= s.winfo_reqheight() for s in w._firm)
                break
    assert woke


def test_a_title_that_needs_another_line_is_not_whole(opened: Callable[[Proof], Window]) -> None:
    """After a resize a title can need a line more than its box has, and the box is there whole all the same."""
    w = opened(Proof("Change?", "T", "u", (Change("Title", "a " * 50, "Another rather long title " * 6),)))
    title = w._headlines[1]
    w._break_lines = lambda: None  # type: ignore[method-assign]  # else it puts that right by itself
    title.configure(height=_lines(title) - 1)
    w._slept, w._seen_all = True, False
    w._look_around()
    assert not w._yes.awake
    title.configure(height=_lines(title))
    w._look_around()
    assert is_awake(w)


def test_the_tags_stand_in_their_new_order(opened: Callable[[Proof], Window]) -> None:
    w = opened(Proof("Change?", "T", "u", (Change("Tags", "vr\ntrain\nold", "train\nquiet\nvr"),)))
    chips = w._chips[0]
    pieces = [i for i in chips.find_all() if str(chips.type(i)) == "text"]
    places = sorted((chips.coords(i)[1], chips.coords(i)[0], str(chips.itemcget(i, "text"))) for i in pieces)  # type: ignore[no-untyped-call]
    assert [text for _, _, text in places] == ["train", "+ quiet", "vr", "\u2212 old"]


def test_a_warning_shows_what_is_hidden_in_a_link_once(opened: Callable[[Proof], Window]) -> None:
    w = opened(Proof("Change?", "T", "u", (Change("Description", "", "https://evil.example/a\u200bb"),)))

    def words(widget: tk.Misc) -> Iterator[str]:
        for child in widget.winfo_children():
            if isinstance(child, tk.Label):
                yield str(child.cget("text"))
            yield from words(child)

    said = next(s for s in words(w.root) if s.startswith("New link"))
    assert said.endswith("https://evil.example/a\u27e8U+200B\u27e9b")


# --- Pictures -------------------------------------------------------------------------------------------------------


def with_pictures(size: tuple[int, int]) -> Proof:
    old, new = (base64.b64encode(jpeg(c, size)).decode() for c in ("navy", "orange"))
    return Proof("Change this video's picture?", "T", "u", (), "why", (Picture(old, new, "Set by you", "from C:\\x"),))


@pytest.mark.parametrize("size", [(1920, 1080), (1080, 1920), (700, 700)])
def test_both_pictures_are_there_whole_and_in_their_shape(
    opened: Callable[[Proof], Window], size: tuple[int, int]
) -> None:
    w = opened(with_pictures(size))
    wait(w, SLEEP_MS + 200)
    assert is_awake(w)
    assert len(w._drawn) == 2
    for place, drawn in w._drawn:
        assert place.winfo_width() >= drawn.width() > 100
        assert place.winfo_height() >= drawn.height() > 100
        assert abs(drawn.width() / drawn.height() - size[0] / size[1]) < 0.03
    (red, _, blue), (red2, _, blue2) = (d.get(20, 20) for _, d in w._drawn)
    assert blue > red
    assert red2 > blue2


def test_yes_sleeps_while_a_picture_is_cut_off(
    opened: Callable[[Proof], Window], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tk.Tk, "winfo_screenheight", lambda _: 420)
    w = opened(with_pictures((1080, 1920)))
    wait(w, SLEEP_MS + 200)
    assert not w._yes.awake
    w.root.minsize(200, 200)
    w.root.geometry(f"{w.root.winfo_width() // 3}x1300")  # high enough, and too narrow
    wait(w, 300)
    assert not w._yes.awake
    w.root.geometry(f"{w.root.winfo_width() * 3}x1300")
    wait(w, 300)
    assert is_awake(w)


# --- A new video ----------------------------------------------------------------------------------------------------

FACTS = NewVideo("1080 \u00d7 1920, 0:13 long, 21.0 MB", "Gaming \u00b7 not made for kids")
NOWHERE = Moving(r"C:\films\new.mp4", "", 1080, 1920, 13)


def test_a_new_video_shows_its_file_and_all_its_words(opened: Callable[[Proof], Window]) -> None:
    changes = (
        Change("Title", "", "A film"),
        Change("Description", "", "One.\u200b\nTwo."),
        Change("Tags", "", "vr\nsword"),
    )
    w = opened(Proof("Upload this video?", "It goes up as private", "", changes, "why", video=FACTS, moving=NOWHERE))
    wait(w, SLEEP_MS + 200)
    assert is_awake(w)
    assert w._headlines[0].get("1.0", "end").strip() == "A film"
    assert w._columns[0].get("1.0", "end").strip() == "One.\u27e8U+200B\u27e9\nTwo."
    pieces = [i for i in w._chips[0].find_all() if str(w._chips[0].type(i)) == "text"]
    assert [str(w._chips[0].itemcget(i, "text")) for i in pieces] == ["vr", "sword"]  # type: ignore[no-untyped-call]


def test_a_long_new_description_has_to_be_read_to_its_end(opened: Callable[[Proof], Window]) -> None:
    w = opened(
        Proof("Upload?", "T", "", (Change("Description", "", "\n".join(LINES)),), "why", video=FACTS, moving=NOWHERE)
    )
    wait(w, SLEEP_MS + 200)
    assert not w._yes.awake
    while float(w._columns[0].yview()[1]) < 1:
        w._columns[0].yview_scroll(5, "units")
        wait(w, 10)
    wait(w, 100)
    assert is_awake(w)


def buttons(widget: tk.Misc) -> Iterator[Button]:
    for child in widget.winfo_children():
        if isinstance(child, Button):
            yield child
        yield from buttons(child)


def test_play_opens_that_very_file(opened: Callable[[Proof], Window], monkeypatch: pytest.MonkeyPatch) -> None:
    played: list[str] = []
    monkeypatch.setattr("night_editor.window._play", played.append)
    w = opened(Proof("Upload?", "T", "", (Change("Title", "", "A film"),), "why", video=FACTS, moving=NOWHERE))
    play = next(b for b in buttons(w.root) if b not in {w._yes, w._no})
    play.press()
    assert played == [], "a click meant for another window"
    wait(w, SLEEP_MS + 100)
    play.press()
    assert played == [NOWHERE.file]
    assert w.said == "nobody"


def test_a_video_moves_stands_still_and_jumps(opened: Callable[[Proof], Window], tmp_path: Path) -> None:
    path = real_film(tmp_path / "x.mp4")
    film = Moving(str(path), hashlib.sha256(path.read_bytes()).hexdigest(), 320, 180, 2)
    w = opened(Proof("Upload?", "T", "", (Change("Title", "", "A film"),), "why", video=FACTS, moving=film))
    screen = w.screen
    assert screen
    wait(w, SLEEP_MS + 900)
    assert is_awake(w)
    assert screen.drawn > 5
    assert abs(screen.face.winfo_width() / screen.face.winfo_height() - 16 / 9) < 0.02

    screen.stop_or_go()
    wait(w, 200)
    drawn = screen.drawn
    wait(w, 300)
    assert screen.drawn == drawn
    screen.jump(1.5)
    wait(w, 600)
    assert screen.drawn == 1, "one picture, although it stands still"
    red, _, blue = screen.picture.get(20, 20)
    assert red > blue
    w._answer("no")
    assert screen._projector.poll() is not None, "nothing goes on behind a closed window"


def test_a_video_that_cannot_be_drawn_says_so_before_yes_wakes(
    opened: Callable[[Proof], Window], tmp_path: Path
) -> None:
    (tmp_path / "x.mp4").write_bytes(b"nothing")
    film = Moving(str(tmp_path / "x.mp4"), hashlib.sha256(b"nothing").hexdigest(), 1080, 1920, 13)
    w = opened(Proof("Upload?", "T", "", (Change("Title", "", "A film"),), "why", video=FACTS, moving=film))
    assert w.screen
    w._slept = True
    w._look_around()
    assert not w._yes.awake
    assert w._hint == "The video is being opened"
    wait(w, SLEEP_MS + 900)
    assert w.screen.drawn == 0
    said = [str(w.screen.bar.itemcget(i, "text")) for i in w.screen.bar.find_all()]  # type: ignore[no-untyped-call]
    assert said == ["Cannot be shown. Use Play"]
    box = w.screen.bar.bbox("all")
    assert box[2] <= w.screen.bar.winfo_width()
    assert box[3] <= w.screen.bar.winfo_height() + 1
    assert is_awake(w)


def test_a_projector_that_hangs_is_given_up(opened: Callable[[Proof], Window], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("night_editor.screen.PATIENCE_MS", 300)
    monkeypatch.setattr("night_editor.screen.Screen._fetch", lambda _: None)
    w = opened(Proof("Upload?", "T", "", (Change("Title", "", "A film"),), "why", video=FACTS, moving=NOWHERE))
    wait(w, SLEEP_MS + 600)
    assert w.screen
    assert w.screen.settled
    assert w.screen._projector.wait(10) is not None
    assert is_awake(w)


def test_a_video_to_publish_is_shown_and_can_be_watched(
    opened: Callable[[Proof], Window], monkeypatch: pytest.MonkeyPatch
) -> None:
    played: list[str] = []
    monkeypatch.setattr("night_editor.window._play", played.append)
    url = "https://www.youtube.com/watch?v=aaaaaaaaaaa"
    still = base64.b64encode(jpeg("navy")).decode()
    w = opened(Proof("Change who can see it?", "T", url, (Change("Visibility", "private", "public"),), still=still))
    wait(w, SLEEP_MS + 200)
    assert is_awake(w)
    assert w._drawn[0][1].width() > 100
    next(b for b in buttons(w.root) if b not in {w._yes, w._no}).press()
    _watch("file:///C:/Windows/notepad.exe")
    assert played == [url]


# --- Found on the real channel (2026-12-24): a window that stayed invisible -----------------------------------------


def test_words_that_wrap_ask_for_no_room(opened: Callable[[Proof], Window]) -> None:
    """Two captions side by side took a pixel from each other in turn, for ever. It took one certain path."""
    w = opened(DEMO)
    short, long = (w._wrapped(w.root, text, w.fonts.text) for text in ("a", "a long caption " * 40))
    assert short.winfo_reqwidth() == long.winfo_reqwidth()


def test_a_window_that_does_not_become_visible_gives_up() -> None:
    root = Path(__file__).parent.parent
    code = (
        f"import sys; sys.path[:0] = {[str(root / 'src')]!r}\n"
        "import time, night_editor.window as w\nfrom night_editor.cli import DEMO\n"
        "w.PATIENCE = 1\nw.Window._place = lambda *_: time.sleep(30)\nw.Window(DEMO, 60)\n"
    )
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=25, check=False).returncode == LATE


# --- Comments --------------------------------------------------------------------------------------------------------


def an_answer(said: str, answer: str) -> Proof:
    still = base64.b64encode(jpeg("navy")).decode()
    return Proof("Send this answer?", "T", "u", (Change("Answer", "", answer),), "why", still=still, answers=said)


def test_an_answer_stands_below_what_it_answers(opened: Callable[[Proof], Window]) -> None:
    w = opened(an_answer("A viewer, 2026-12-23:\nWhich headset?", "A Quest 3."))
    wait(w, SLEEP_MS + 200)
    assert is_awake(w)
    (said,), (answer,) = w._quoted, w._columns
    assert "Which headset?" in said.get("1.0", "end") and "A Quest 3." in answer.get("1.0", "end")
    assert said.winfo_rooty() + said.winfo_height() < answer.winfo_rooty()


def test_a_flood_from_somebody_else_does_not_push_the_answer_away(opened: Callable[[Proof], Window]) -> None:
    w = opened(an_answer("\n".join(LINES), "\n".join(LINES[:60])))
    wait(w, SLEEP_MS + 200)
    (said,), (answer,) = w._quoted, w._columns
    assert int(said.cget("height")) == 7
    assert answer.winfo_height() > said.winfo_height()
    for text in (answer, said):
        assert not w._yes.awake, "both have to be read to their end"
        for part in range(81):
            text.yview_moveto(part / 80)
            w.root.update()
    assert is_awake(w)


def test_nothing_hides_below_empty_lines(opened: Callable[[Proof], Window]) -> None:
    """A Yes to the first line can be a Yes to the last as well."""
    w = opened(an_answer("A viewer:\nDo you like cats?" + "\n " * 90 + "\nAnd crime?", "Yes!"))
    wait(w, SLEEP_MS + 200)
    assert is_awake(w)
    shown = w._quoted[0].get("1.0", "end")
    assert "\u27e890 empty lines\u27e9\nAnd crime?" in shown
    assert _lines(w._quoted[0]) <= int(w._quoted[0].cget("height")), "all of it stands there"


def test_a_comment_can_be_put_away_with_the_window(opened: Callable[[Proof], Window]) -> None:
    w = opened(an_answer("\n".join(LINES), "Thank you!"))
    assert w._done is not None
    w._done.press()
    assert w.said == "nobody", "not by a click that was meant for another window"
    wait(w, SLEEP_MS + 200)
    assert not w._yes.awake, "no comment has to be read to its end to need no answer"
    assert w._clock.winfo_rootx() + w._clock.winfo_reqwidth() <= w._done.winfo_rootx(), "the hint is not cut off"
    assert w._done.winfo_rootx() + w._done.winfo_width() <= w._no.winfo_rootx()
    assert w._no.winfo_height() == w._done.winfo_height()
    w._done.press()
    assert w.said == "done"


def test_only_an_answer_can_be_unnecessary(opened: Callable[[Proof], Window]) -> None:
    assert opened(DEMO)._done is None


def test_what_is_hidden_in_a_strangers_comment_is_written_out(opened: Callable[[Proof], Window]) -> None:
    w = opened(an_answer("A viewer:\nNi\u200bce", "Yes!"))
    assert "Ni\u27e8" in w._quoted[0].get("1.0", "end")


# --- Found on the real channel (2026-12-24): a Yes that could not wake ----------------------------------------------


def an_upload(tmp_path: Path, size: tuple[int, int], links: int) -> Proof:
    film = real_film(tmp_path / "a rather long name, as the names of films are.mp4", size=size)
    m = Moving(str(film), hashlib.sha256(film.read_bytes()).hexdigest(), *size, 2)
    words = "\n".join(["What it is about.", *(f"More of it: https://example.com/{i}" for i in range(links)), "Bye."])
    changes = (Change("Title", "", "A film"), Change("Description", "", words), Change("Tags", "", FEW))
    about = NewVideo("1080 x 1920, 0:11 long, 21.7 MB", "Gaming, spoken language en-US, words in en, not made for kids")
    return Proof("Upload this video?", "It goes up as private", "", changes, "why " * 12, video=about, moving=m)


@pytest.mark.parametrize("links", [0, 1, 2, 4])
@pytest.mark.parametrize("size", [(180, 320), (320, 180)])
def test_the_video_leaves_room_for_whatever_stands_above_it(
    opened: Callable[[Proof], Window], tmp_path: Path, size: tuple[int, int], links: int
) -> None:
    """One link more was one line more, and the window asked to be made larger than it could be."""
    w = opened(an_upload(tmp_path, size, links))
    wait(w, SLEEP_MS + 200)
    assert is_awake(w), w._hint
    assert w.root.winfo_height() <= w.root.winfo_screenheight()


def test_when_the_time_runs_out_it_says_whether_yes_was_awake(opened: Callable[[Proof], Window]) -> None:
    for proof, said in ((SPREAD, "asleep"), (DEMO, "nobody")):
        w = opened(proof)
        wait(w, SLEEP_MS + 200)
        assert is_awake(w) is (said == "nobody")
        w._left = 0
        w._tick()
        answer, w.said = w.said, "it is closed already"
        assert answer == said
