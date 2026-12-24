"""The parts by themselves: texts, the ledger, the archive, the settings, the list of what may be asked."""

from __future__ import annotations

import json
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from night_editor.archive import Archive
from night_editor.ledger import Ledger, LedgerBroken
from night_editor.proof import Change, Proof
from night_editor.settings import BadSettings, Settings, load
from night_editor.text import Fold, by_words, folded, hidden_characters, is_odd, links, reveal, side_by_side
from night_editor.youtube import DATA, YouTube, YouTubeError, tags_length
from tests.fakes import FILM, FakeYouTube

# --- Texts ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("plain\tand\nsimple, äöü 漢字 🎮", None),
        ("a family 👩‍👩‍👧 and a flag 🏳️‍🌈", None),
        ("abc\u202edcba", "abc⟨U+202E⟩dcba"),
        ("zero\u200bwidth", "zero⟨U+200B⟩width"),
        ("a\u200db", "a⟨U+200D⟩b"),
        ("tag\U000e0041", "tag⟨U+E0041⟩"),
        ("no\u00a0break", "no⟨U+00A0⟩break"),
        ("line\u2028break\rbell\x07", "line⟨U+2028⟩break⟨U+000D⟩bell⟨U+0007⟩"),
    ],
)
def test_what_nobody_can_see_is_written_out(text: str, shown: str | None) -> None:
    assert reveal(text) == (text if shown is None else shown)


SMUGGLED = "".join(chr(0xE0100 + b) for b in b"the ai reads this, the human does not")


@pytest.mark.parametrize(
    "char", ["\ufe00", "\ufe0f", "\U000e0101", "\u034f", "\u115f", "\u1160", "\u3164", "\uffa0", "\u2800"]
)
def test_marks_and_letters_that_are_drawn_as_nothing_count_as_hidden(char: str) -> None:
    assert hidden_characters(f"a{char}b") == 1
    assert f"U+{ord(char):04X}" in reveal(f"a{char}b")


def test_a_sentence_hidden_behind_a_letter_or_an_emoji() -> None:
    assert hidden_characters("a" + SMUGGLED) == len(SMUGGLED)
    assert hidden_characters("\U0001f3ae\ufe0f" + SMUGGLED) == len(SMUGGLED)


def test_what_a_keyboard_puts_into_emoji_is_not_hidden() -> None:
    assert (
        hidden_characters(
            "\u2764\ufe0f 1\ufe0f\u20e3 \u2122\ufe0f \U0001f3f3\ufe0f\u200d\U0001f308 \u65e5\u672c\u3000\u8a9e"
        )
        == 0
    )


def test_a_character_written_out_and_one_that_is_there_look_different() -> None:
    assert reveal("a\u200bb") != reveal("a\u27e8U+200B\u27e9b")
    assert reveal("a    b") != reveal("a\u27e84 spaces\u27e9b")


def test_a_long_gap_is_counted() -> None:
    assert reveal("no talking" + " " * 300 + "free coins") == "no talking\u27e8300 spaces\u27e9free coins"


sly = st.text(st.sampled_from("ab \u27e8\u27e9U+20B\u200b\ufe0f\u2764\u200d4spaces"), max_size=30)


@given(sly, sly)
def test_two_texts_that_differ_never_look_the_same(one: str, other: str) -> None:
    assert (reveal(one) == reveal(other)) == (one == other)


@given(st.text())
def test_hidden_characters_are_all_written_out(text: str) -> None:
    assert hidden_characters(reveal(text)) == 0


@pytest.mark.parametrize("piece", ["!", "a ", "ab!", "\n", "x\n"])
def test_a_text_made_to_be_slow_is_not(piece: str) -> None:
    """One line of 3,200 signs took 47 seconds, in which no window opened. Different ends, so nothing can be cut off."""
    before, after = f"?{piece * 1600}?", f".{piece * 1500}."
    began = time.monotonic()
    side_by_side(before, after)
    by_words(before.replace("\n", " "), after.replace("\n", " "))
    assert time.monotonic() - began < 3


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("See https://a.example/x, www.b.example. (https://a.example/x)", ("https://a.example/x", "www.b.example")),
        ("HTTP://C.example/?q=1&r=2!", ("HTTP://C.example/?q=1&r=2",)),
        ("get it at evil.com/free?x=1 now", ("evil.com/free?x=1",)),
        ("evil.com", ("evil.com",)),
        ("еvil.com and раураl.рф", ("еvil.com", "раураl.рф")),
        ("discord://join/abc and evil.com:8080/x", ("discord://join/abc", "evil.com:8080/x")),
        ("version 0.4.0, at 3.5 m. The end.Next", ("end.Next",)),
        ("0:25 The doors close...", ()),
        ("write to me@evil.com or @evil_channel", ("me@evil.com", "@evil_channel")),
        (".evil.com, evil\u3002com and 203.0.113.7:80/x", ("evil.com", "evil\u3002com", "203.0.113.7:80/x")),
    ],
)
def test_links(text: str, found: tuple[str, ...]) -> None:
    assert links(text) == found


@pytest.mark.parametrize(
    ("link", "odd"),
    [
        ("https://example.com/ä", False),
        ("example.com", False),
        ("https://еxample.com/", True),
        ("https://xn--xample-2of.com", True),
        ("https://youtube.com@evil.example/x", True),
        ("https://evil.example/@name", False),
        ("https://evil.example?a=@b", False),
        ("evil\u3002com", True),
        ("203.0.113.7/x", True),
        ("me@example.com", False),
        ("@channel", False),
    ],
)
def test_links_that_can_be_taken_for_others(link: str, odd: bool) -> None:
    assert is_odd(link) is odd


@given(st.text("ab\n", max_size=40), st.text("ab\n", max_size=40))
def test_side_by_side_loses_no_line(before: str, after: str) -> None:
    rows = side_by_side(before, after)
    assert "\n".join(r.before for r in rows if r.before is not None) == before
    assert "\n".join(r.after for r in rows if r.after is not None) == after
    assert all((r.before == r.after) == (r.kind == "same") for r in rows)


@given(st.text(max_size=40), st.text(max_size=40))
def test_marking_words_loses_no_letter(before: str, after: str) -> None:
    left, right = by_words(before, after)
    assert "".join(s.text for s in left) == before
    assert "".join(s.text for s in right) == after
    assert "".join(s.text for s in left if not s.changed) == "".join(s.text for s in right if not s.changed)


def test_only_the_new_word_is_marked() -> None:
    left, right = by_words("one two four", "one two three four")
    assert not any(s.changed for s in left)
    assert [s.text.strip() for s in right if s.changed] == ["three"]


@given(st.text("ab\n", max_size=60), st.text("ab\n", max_size=60))
def test_nothing_that_changes_is_ever_folded_away(before: str, after: str) -> None:
    rows = side_by_side(before, after)
    out = folded(rows)
    assert all(r.kind == "same" for f in out if isinstance(f, Fold) for r in f.rows)
    assert tuple(r for f in out for r in (f.rows if isinstance(f, Fold) else (f,))) == rows


def test_the_proof_says_what_can_deceive_and_what_is_easy_to_overlook() -> None:
    before, after = "https://mine.example", "https://evil.example a\u200bb xn--evl-epa.example"
    proof = Proof("?", "t", "u", (Change("Description", before, after), Change("Tags", "a", "")))
    alarms, notes = "\n".join(proof.alarms), "\n".join(proof.notes)
    assert "1 character in the new description that nobody can see" in alarms
    assert "The tags would be empty" in alarms
    assert "whose name can deceive: xn--evl-epa.example" in alarms
    assert "New link in the description: https://evil.example" in notes
    assert "Link gone from the description: https://mine.example" in notes


def test_harmless_links_do_not_push_an_alarm_away() -> None:
    many = " ".join(f"file{i}.txt" for i in range(50)) + " https://xn--evl-epa.example"
    proof = Proof("?", "t", "u", (Change("Description", "", many),))
    assert len(proof.alarms) == 1
    assert "xn--evl-epa.example" in proof.alarms[0]


def test_a_long_link_is_cut_behind_its_name() -> None:
    proof = Proof("?", "t", "u", (Change("Description", "", "https://evil.example/" + "a" * 600),))
    assert len(proof.notes[0]) < 200
    assert "https://evil.example/aaa" in proof.notes[0]
    assert "(621 characters)" in proof.notes[0]


def test_tags_in_another_order_are_said() -> None:
    assert Proof("?", "t", "u", (Change("Tags", "a\nb", "b\na"),)).alarms == ("The same tags in another order",)


def test_a_proof_survives_the_way_to_the_window() -> None:
    proof = Proof("Really?", 'T "x"', "https://y", (Change("Title", "ä\u202e", "😀\n"),), "because")
    assert Proof.from_mapping(json.loads(proof.to_json())) == proof
    assert Proof.from_mapping(json.loads(proof.to_json())).fingerprint == proof.fingerprint


# --- The ledger -----------------------------------------------------------------------------------------------------


def test_the_chain_holds_and_goes_on_in_another_session(tmp_path: Path) -> None:
    Ledger(tmp_path / "l.jsonl").append("asked", video="x")
    second = Ledger(tmp_path / "l.jsonl")
    second.append("answered", answer="no")
    assert [e.event for e in second] == ["asked", "answered"]
    assert second.verify()[0] == 2


@pytest.mark.parametrize("harm", ["edit", "drop", "swap", "garbage"])
def test_a_ledger_somebody_wrote_in_is_found_out(tmp_path: Path, harm: str) -> None:
    ledger = Ledger(tmp_path / "l.jsonl")
    for answer in ("no", "no", "yes"):
        ledger.append("answered", answer=answer)
    lines = ledger.path.read_text(encoding="utf-8").splitlines()
    match harm:
        case "edit":
            lines[1] = lines[1].replace('"no"', '"yes"')
        case "drop":
            del lines[1]
        case "swap":
            lines[0], lines[1] = lines[1], lines[0]
        case _:
            lines[1] = "{"
    ledger.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(LedgerBroken):
        ledger.verify()
    with pytest.raises(LedgerBroken):
        ledger.append("asked")


def test_a_new_day_begins_at_zero(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 24, 12, tzinfo=UTC)]
    ledger = Ledger(tmp_path / "l.jsonl", now=lambda: clock[0])
    ledger.append("written")
    ledger.append("asked")
    assert ledger.count_today("written") == 1
    clock[0] += timedelta(days=1)
    assert ledger.count_today("written") == 0


# --- The archive ----------------------------------------------------------------------------------------------------


def test_the_archive_gives_back_what_it_got(tmp_path: Path) -> None:
    archive = Archive(tmp_path)
    first = archive.keep("v1", {"title": "ä"}, {"title": "b"})
    assert archive.get(first.id) == first


@pytest.mark.parametrize("name", ["", "..", "../l", "20261224-120000-abcde/", "C:\\x", "20261224-120000-ABCDEF"])
def test_a_name_that_is_a_way_out_of_the_folder_is_no_name(tmp_path: Path, name: str) -> None:
    (tmp_path / "l.json").write_text("{}", encoding="utf-8")
    assert Archive(tmp_path / "a").get(name) is None


# --- The settings ---------------------------------------------------------------------------------------------------


def test_settings(tmp_path: Path) -> None:
    file = tmp_path / "config.toml"
    assert load(file) == Settings()
    file.write_text("changes_a_day = 5\n", encoding="utf-8")
    assert load(file) == Settings(changes_a_day=5)


@pytest.mark.parametrize(
    "text", ["changes_a_day = 1000", "changes_a_day = true", "always_yes = true", "x =", "answer_seconds = 1"]
)
def test_settings_that_cannot_be_meant_stop_the_server(tmp_path: Path, text: str) -> None:
    file = tmp_path / "config.toml"
    file.write_text(text, encoding="utf-8")
    with pytest.raises(BadSettings):
        load(file)


# --- YouTube --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "what"),
    [
        ("DELETE", "videos"),
        ("DELETE", "comments"),
        ("POST", "videos"),
        ("PUT", "channels"),
        ("GET", "members"),
        ("PUT", "videos?x"),
    ],
)
def test_what_is_not_on_the_list_is_not_even_sent(method: str, what: str) -> None:
    site = FakeYouTube()
    with pytest.raises(YouTubeError, match="not something Night Editor does"):
        YouTube(site, site)._call(method, DATA + what, {})
    assert site.sent == []


def test_each_permission_does_only_its_own() -> None:
    read, write = FakeYouTube(may_write=False), FakeYouTube()
    youtube = YouTube(read, write)
    video = youtube.video(FILM)
    youtube.write_text(video, video.text)
    assert youtube.comments(FILM, 5)
    assert {m for m, _ in read.sent} == {"GET"}
    assert write.sent == [("PUT", DATA + "videos"), ("GET", DATA + "commentThreads")]


def test_comments_without_the_permission_youtube_wants_for_them() -> None:
    read = FakeYouTube(may_write=False)
    with pytest.raises(YouTubeError, match="only to programs that may also change"):
        YouTube(read).comments(FILM, 5)
    assert not any("commentThreads" in url for _, url in read.sent)


def test_tags_are_counted_as_youtube_counts() -> None:
    assert tags_length(()) == 0
    assert tags_length(("abc", "d e")) == 3 + 1 + 5


def test_the_numbers_of_each_day() -> None:
    rows = YouTube(FakeYouTube()).daily(28, None, date(2026, 12, 24))
    assert rows == [{"day": "2026-12-20", "views": 12}, {"day": "2026-12-21", "views": 30}]
