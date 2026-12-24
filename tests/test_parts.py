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
        ("plain and\nsimple, äöü 漢字 🎮", None),
        ("a\ttab", "a⟨U+0009⟩tab"),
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


sly = st.text(
    st.sampled_from("ab \u3000\t\u27e8\u27e9U+20B\u200b\ufe0f\u2764\u200d\u0323\u0e31\u1cf74 widespaces"), max_size=30
)


@given(sly, sly)
def test_two_texts_that_differ_never_look_the_same(one: str, other: str) -> None:
    assert (reveal(one) == reveal(other)) == (one == other)


@given(st.text())
def test_hidden_characters_are_all_written_out(text: str) -> None:
    assert hidden_characters(reveal(text)) == 0


@pytest.mark.parametrize("gap", [" ", "\n"])
def test_a_text_made_to_be_slow_is_not(gap: str) -> None:
    """Two letters over and over, in another order: one line of 3,200 signs took 47 seconds, and no window opened."""
    before, after = f"a{gap}b{gap}" * 800, f"b{gap}a{gap}a{gap}b{gap}" * 400
    began = time.monotonic()
    side_by_side(before, after)
    by_words(before, after)
    assert time.monotonic() - began < 5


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
    assert Proof("?", "t", "u", (Change("Tags", "a\nb", "b\na"),)).alarms == (
        "The tags that stay are in another order",
    )


def test_a_proof_survives_the_way_to_the_window() -> None:
    proof = Proof("Really?", 'T "x"', "https://y", (Change("Title", "ä\u202e", "😀\n"),), "because")
    assert Proof.from_mapping(json.loads(proof.to_json())) == proof
    assert Proof.from_mapping(json.loads(proof.to_json())).fingerprint == proof.fingerprint


# --- What a second review broke (2026-12-24) -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "char", ["\u1cf7", "\u1ce1", "\u239b", "\u23ac", "\u20e8", "\ufffc", "\U0001d159", "\U00016fe4", "\t"]
)
def test_what_common_fonts_draw_as_nothing_counts_as_hidden(char: str) -> None:
    assert hidden_characters(f"a{char}b") == 1


def test_a_pile_of_marks_is_not_two_small_accents() -> None:
    assert hidden_characters("o" + "\u0323\u0325" * 64) == 126
    assert hidden_characters("o" + "".join(chr(0x300 + i) for i in range(30))) == 26
    assert hidden_characters("a\u0e31") == 1, "a mark of another script than its letter"


@pytest.mark.parametrize(
    "text",
    [
        "e\u0301 Vie\u0323\u0302t",
        "\u0e17\u0e35\u0e48\u0e19\u0e35\u0e48",
        "\u0939\u093f\u0928\u094d\u0926\u0940",
        "\u05e9\u05b8\u05c1\u05dc\u05d5\u05b9\u05dd",
    ],
)
def test_the_marks_of_living_scripts_are_not_hidden(text: str) -> None:
    assert hidden_characters(text) == 0


def test_bits_behind_plain_signs_are_not_emoji() -> None:
    assert hidden_characters("+\ufe0f+ =\ufe0f |\ufe0f +\u200d+") == 4
    assert hidden_characters("\u2139\ufe0f \u203c\ufe0f \u2194\ufe0f \U0001f642\u200d\u2194\ufe0f \u25fc\ufe0f") == 0


def test_a_text_may_begin_with_a_mark() -> None:
    assert reveal("\u0301a") == "\u0301a"
    assert reveal("\u0e31a") == "\u27e8U+0E31\u27e9a"


def test_a_hidden_character_exchanged_for_another_is_a_new_one() -> None:
    alarms = Proof("?", "t", "u", (Change("Title", "one \u200b two", "one two\u202e x"),)).alarms
    assert alarms == ("1 character in the new title that nobody can see: look for \u27e8 \u27e9",)


def test_gaps_of_wide_spaces_are_counted_as_well() -> None:
    assert reveal("a" + "\u3000" * 250 + "b") == "a\u27e8250 wide spaces\u27e9b"
    assert reveal("a   \u3000b") == "a\u27e83 spaces\u27e9\u27e81 wide space\u27e9b"


@pytest.mark.parametrize(
    "sly", ["https://evil.example\u2800\u2800(your own channel)", "https://evil.example\u202e/moc.ebutuoy"]
)
def test_an_alarm_does_not_repeat_what_deceives(sly: str) -> None:
    alarms = Proof("?", "t", "u", (Change("Description", "", sly),)).alarms
    assert hidden_characters("".join(alarms)) == 0
    assert any("\u27e8U+2" in a and "evil.example" in a for a in alarms)


def test_the_end_of_a_long_name_is_never_cut_off() -> None:
    link = "https://www.youtube.com.watch." + "a" * 200 + ".evil-shop.com/" + "b" * 200
    (note,) = Proof("?", "t", "u", (Change("Description", "", link),)).notes
    assert "evil-shop.com" in note
    assert len(note) < 200


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("@@evil.com", ("@evil.com",)),
        (".@evilchannel", ("@evilchannel",)),
        ("https://bit.ly/abc'def", ("https://bit.ly/abc'def",)),
        ("'https://bit.ly/abc'", ("https://bit.ly/abc",)),
        ("https://mine.example/x,https://evil.example", ("https://mine.example/x", "https://evil.example")),
        ("mine.example/x,https://evil.example", ("mine.example/x", "https://evil.example")),
    ],
)
def test_links_that_were_overlooked(text: str, found: tuple[str, ...]) -> None:
    assert links(text) == found


def test_real_links_come_before_what_only_looks_like_one() -> None:
    odd = Proof(
        "?", "t", "u", (Change("Description", "", "caf\u00e9.Next z\u00fc.De \u00fc.Ab https://xn--ppl-pla.example"),)
    )
    assert "https://xn--ppl-pla.example" in odd.alarms[0]
    assert odd.alarms[-1] == "And 1 more new links like that"
    plain = Proof(
        "?", "t", "u", (Change("Description", "gone.example", "a.txt b.txt c.txt d.txt https://evil.example"),)
    )
    assert plain.notes[0].endswith("https://evil.example")
    assert plain.notes[-1].startswith("Link gone")


@pytest.mark.parametrize(
    ("before", "after", "said"),
    [
        ("vr\ntrain\ntokyo", "tokyo\ntrain\nvr\nquiet", "in another order"),
        ("a\na\nb", "a\nb", "less often"),
    ],
)
def test_tags_that_only_move_are_said_beside_a_new_one(before: str, after: str, said: str) -> None:
    (alarm,) = Proof("?", "t", "u", (Change("Tags", before, after),)).alarms
    assert said in alarm


@pytest.mark.parametrize("old", ["a" * 5000, "a." * 2500, "a@" * 2500, "ab-" * 1600, "https" * 1000])
def test_alarms_do_not_take_minutes(old: str) -> None:
    new = " ".join(f"b{i}.ru" for i in range(700))
    began = time.monotonic()
    proof = Proof("?", "t", "u", (Change("Description", old, new), Change("Title", new, old)))
    assert proof.notes
    assert len(proof.alarms) < 9
    assert time.monotonic() - began < 5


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
        ("PUT", "comments"),
        ("POST", "comments/setModerationStatus"),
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
