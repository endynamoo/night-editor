"""The parts by themselves: texts, the ledger, the archive, the settings, the list of what may be asked."""

from __future__ import annotations

import json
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


@given(st.text())
def test_two_texts_that_differ_never_look_the_same_by_hidden_characters(text: str) -> None:
    assert hidden_characters(text) == 0 or reveal(text) != text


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


def test_the_proof_warns_of_what_is_easy_to_overlook() -> None:
    proof = Proof(
        "?",
        "t",
        "u",
        (Change("Description", "https://mine.example", "https://evil.example a\u200bb"), Change("Tags", "a", "")),
    )
    said = "\n".join(proof.warnings)
    assert "New link in the description: https://evil.example" in said
    assert "Link gone from the description: https://mine.example" in said
    assert "1 character in the new description that nobody can see" in said
    assert "The tags would be empty" in said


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
    assert archive.newest(5) == [first]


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
