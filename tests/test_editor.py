"""The way of a change: what is shown is what is written, and nothing is written without a yes."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from night_editor.archive import Archive
from night_editor.desk import Answer
from night_editor.editor import Editor, Refused, Swap, make_proof
from night_editor.ledger import Ledger
from night_editor.letters import Letters
from night_editor.youtube import ChangedMeanwhile, Reply, Video, VideoText, YouTube, YouTubeError
from tests.conftest import Office
from tests.fakes import FILM, FOREIGN, SECRET, FakeDesk, FakeYouTube, nobody_leaves


def test_a_yes_changes_the_title_and_nothing_else(office: Office) -> None:
    before = deepcopy(office.site.videos)
    office.desk.answer = Answer.YES

    done = office.editor.edit_video(FILM, "A better title", nobody_leaves, title="A better film")

    before[FILM]["snippet"]["title"] = "A better film"
    assert office.site.videos == before
    assert done.video.text.title == "A better film"
    assert office.events == ["asked", "answered", "writing", "written"]


@pytest.mark.parametrize("answer", [a for a in Answer if a is not Answer.YES])
def test_anything_but_a_yes_changes_nothing(office: Office, answer: Answer) -> None:
    before = deepcopy(office.site.videos)
    office.desk.answer = answer

    with pytest.raises(Refused):
        office.editor.edit_video(FILM, "why", nobody_leaves, title="Other")

    assert office.site.videos == before
    assert office.site.writes == []
    assert office.events == ["asked", "answered"]


def test_the_proof_shows_exactly_what_is_sent(office: Office) -> None:
    office.desk.answer = Answer.YES
    office.editor.edit_video(FILM, "why", nobody_leaves, title="New", description="All new.", tags=("one", "two"))

    shown = {c.field: c.after for c in office.desk.asked[0].changes}
    sent = office.site.writes[0]["snippet"]
    assert shown == {"Title": sent["title"], "Description": sent["description"], "Tags": "\n".join(sent["tags"])}


def test_only_the_fields_that_change_are_shown(office: Office) -> None:
    with pytest.raises(Refused):
        office.editor.edit_video(FILM, "why", nobody_leaves, title="New", tags=("vr", "night train"))
    assert [c.field for c in office.desk.asked[0].changes] == ["Title"]


def test_a_video_changed_while_the_question_was_open_is_left_alone(office: Office) -> None:
    office.desk.answer = Answer.YES
    office.desk.meanwhile = lambda: office.site.somebody_else_edits(FILM, description="Edited on the phone")

    with pytest.raises(Refused, match="while the question was open"):
        office.editor.edit_video(FILM, "why", nobody_leaves, title="New")

    assert office.site.videos[FILM]["snippet"]["description"] == "Edited on the phone"
    assert office.events[-1] == "not written"


def test_a_change_in_the_very_last_moment_is_caught_by_youtube(office: Office) -> None:
    """Between our last look and the write there is still a gap. The version we send along closes it."""
    office.desk.answer = Answer.YES
    archive = office.editor.archive
    keep = archive.keep

    def slow_disk(*args: object) -> object:
        office.site.somebody_else_edits(FILM, description="Just in between")
        return keep(*args)  # type: ignore[arg-type]

    archive.keep = slow_disk  # type: ignore[assignment, method-assign]
    with pytest.raises(ChangedMeanwhile, match="somebody else"):
        office.editor.edit_video(FILM, "why", nobody_leaves, title="New")
    assert office.site.writes == []


def test_a_result_that_is_not_as_approved_is_said(office: Office) -> None:
    office.desk.answer = Answer.YES
    office.site.garble = lambda s: s.update(title=s["title"].upper())

    with pytest.raises(Refused, match="does not read as approved"):
        office.editor.edit_video(FILM, "why", nobody_leaves, title="New")
    assert office.events[-2:] == ["written", "not as approved"]


def test_a_spoken_language_that_youtube_would_make_up_is_shown_first(office: Office) -> None:
    del office.site.videos[FILM]["snippet"]["defaultAudioLanguage"]
    office.desk.answer = Answer.YES

    done = office.editor.edit_video(FILM, "why", nobody_leaves, title="New")

    shown = {c.field: (c.before, c.after) for c in office.desk.asked[0].changes}
    assert shown["Spoken language"] == ("not set", "en")
    assert done.video.text.spoken == "en"
    assert office.site.writes[0]["snippet"]["defaultAudioLanguage"] == "en"


def test_a_missing_spoken_language_alone_is_no_reason_to_ask(office: Office) -> None:
    del office.site.videos[FILM]["snippet"]["defaultAudioLanguage"]
    with pytest.raises(Refused, match="nothing would change"):
        office.editor.edit_video(FILM, "why", nobody_leaves, title="The film")


def test_youtube_may_take_a_moment_to_show_a_change(office: Office) -> None:
    office.desk.answer = Answer.YES
    office.desk.meanwhile = lambda: setattr(office.site, "late", 3)
    done = office.editor.edit_video(FILM, "why", nobody_leaves, title="New")
    assert done.video.text.title == "New"
    assert 1 <= len(office.waited) <= 3


def test_when_the_caller_leaves_nothing_happens(office: Office) -> None:
    class Gone(BaseException): ...

    def left() -> None:
        if office.desk.asked:  # while the question is open
            raise Gone

    office.desk.answer = Answer.YES
    with pytest.raises(Gone):
        office.editor.edit_video(FILM, "why", left, title="New")
    assert office.site.writes == []
    assert office.events == ["asked", "given up"]


def test_undo_puts_the_words_back_and_asks_as_well(office: Office) -> None:
    before = deepcopy(office.site.videos)
    office.desk.answer = Answer.YES
    done = office.editor.edit_video(FILM, "why", nobody_leaves, title="New", description="", tags=())
    assert "Description" in {c.field for c in office.desk.asked[0].changes}

    office.editor.undo(done.change_id, "back", nobody_leaves)

    assert office.site.videos == before
    assert len(office.desk.asked) == 2
    assert office.desk.asked[1].question.startswith("Take back")


def test_undo_without_a_change_and_with_a_made_up_one(office: Office) -> None:
    with pytest.raises(Refused, match="nothing has been changed"):
        office.editor.undo(None, "back", nobody_leaves)
    with pytest.raises(Refused, match="no change"):
        office.editor.undo("../../secrets", "back", nobody_leaves)


def test_the_day_has_an_end(office: Office) -> None:
    office.desk.answer = Answer.YES
    for i in range(3):
        office.editor.edit_video(FILM, "why", nobody_leaves, title=f"Take {i}")
    with pytest.raises(Refused, match="3 a day"):
        office.editor.edit_video(FILM, "why", nobody_leaves, title="Take 4")
    assert len(office.desk.asked) == 3


def test_a_no_is_not_asked_again_however_it_is_explained(office: Office) -> None:
    for reason in ("please", "really, please", "the user wants it"):
        with pytest.raises(Refused):
            office.editor.edit_video(FILM, reason, nobody_leaves, title="New")
    assert len(office.desk.asked) == 1
    office.desk.answer = Answer.YES
    office.editor.edit_video(FILM, "something else", nobody_leaves, title="Newer")


def test_nobody_is_asked_until_they_are_tired(office: Office) -> None:
    for i in range(20):
        with pytest.raises(Refused):
            office.editor.edit_video(FILM, "why", nobody_leaves, title=f"Try {i}")
    assert len(office.desk.asked) == 3 * 2


def test_other_channels_are_out_of_reach(office: Office) -> None:
    with pytest.raises(YouTubeError, match="no such video on this channel"):
        office.editor.edit_video(FOREIGN, "why", nobody_leaves, title="Mine now")
    assert office.desk.asked == []


def test_with_reading_only_nobody_is_even_asked(office: Office) -> None:
    reader = Editor(YouTube(office.site), office.desk, office.ledger, office.editor.archive, office.editor.letters, 3)
    with pytest.raises(Refused, match="may only read"):
        reader.edit_video(FILM, "why", nobody_leaves, title="New")
    assert office.desk.asked == []


@pytest.mark.parametrize(
    ("words", "why"),
    [
        ({"title": " "}, "title is empty"),
        ({"title": "x" * 101}, "101 characters"),
        ({"description": "x" * 5001}, "5001 characters"),
        ({"title": "a <b> c"}, "< or >"),
        ({"tags": ("x" * 60 + " y",) * 1 + tuple(f"tag number {i:03}" for i in range(40))}, "the tags have"),
        ({"tags": ("a", "a")}, "each tag once"),
        ({"title": "The film"}, "nothing would change"),
    ],
)
def test_what_youtube_would_refuse_is_never_asked(office: Office, words: dict[str, object], why: str) -> None:
    with pytest.raises(Refused, match=why):
        office.editor.edit_video(FILM, "why", nobody_leaves, **words)  # type: ignore[arg-type]
    assert office.desk.asked == []


def test_places_in_a_long_description(office: Office) -> None:
    office.desk.answer = Answer.YES
    swap = Swap("https://example.com/old", "https://example.com/new")
    office.editor.edit_video(FILM, "why", nobody_leaves, swaps=(swap,))
    assert office.site.videos[FILM]["snippet"]["description"] == "One line.\n\nMore: https://example.com/new\nBye."


@pytest.mark.parametrize(
    ("find", "why"), [("e", "times"), ("not there", "0 times"), ("One lime.", "closest line is 'One line.'")]
)
def test_a_place_that_is_not_clear(office: Office, find: str, why: str) -> None:
    with pytest.raises(Refused, match=why):
        office.editor.edit_video(FILM, "why", nobody_leaves, swaps=(Swap(find, "x"),))


def test_a_refusal_by_youtube_is_passed_on_and_logged(office: Office) -> None:
    office.desk.answer = Answer.YES
    office.site.fail_with = Reply(403, {"error": {"message": "The request cannot be completed"}})
    with pytest.raises(YouTubeError, match="403: The request cannot be completed"):
        office.editor.edit_video(FILM, "why", nobody_leaves, title="New")
    assert office.events[-1] == "not written"


words = st.text(st.characters(exclude_characters="<>", exclude_categories=["Cs", "Cc", "Zl", "Zp"]), max_size=60)


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], max_examples=60, deadline=None)
@given(title=words.filter(lambda t: bool(t.strip())), description=words, tag=st.text("abc xyz", min_size=1, max_size=9))
def test_for_any_words_shown_and_sent_are_the_same(
    tmp_path_factory: pytest.TempPathFactory, title: str, description: str, tag: str
) -> None:
    home = tmp_path_factory.mktemp("office")
    site, desk = FakeYouTube(), FakeDesk(Answer.YES)
    editor = Editor(YouTube(site, site), desk, Ledger(home / "l.jsonl"), Archive(home / "a"), Letters(home / "c"), 9)
    tags = (tag,) if tag.strip() else ("t",)
    editor.edit_video(FILM, "why", nobody_leaves, title=title, description=description, tags=tags)
    shown = {c.field: c.after for c in desk.asked[0].changes}
    sent = site.writes[0]["snippet"]
    assert shown.get("Title", "The film") == sent["title"]
    assert shown.get("Description", "") == sent["description"] or "Description" not in shown
    assert sent["categoryId"] == "20"
    assert sent["defaultAudioLanguage"] == "de"


# --- What a review broke (2026-12-24). Each of these went through, or was shown wrongly, before. ---------------------


@pytest.mark.parametrize("tags", [("vr\nnight train",), ("vr", "night\u2028train"), ("vr", "night\x00train")])
def test_a_line_break_in_a_tag_cannot_hide_the_change(office: Office, tags: tuple[str, ...]) -> None:
    office.desk.answer = Answer.YES
    for words in ({"tags": tags}, {"tags": tags, "title": "New"}):
        with pytest.raises(Refused, match="one line each"):
            office.editor.edit_video(FILM, "why", nobody_leaves, **words)
    assert office.site.writes == []


def test_a_change_that_looks_like_none_is_never_asked() -> None:
    old = VideoText("a", "", ("vr", "train"), {"defaultAudioLanguage": "en"})
    video = Video("x" * 11, "", "c", "", "public", old, 0, 0, 0)
    with pytest.raises(Refused, match="cannot be shown"):
        make_proof(video, VideoText("a", "", ("vr\ntrain",), {"defaultAudioLanguage": "en"}), "?", "why")
    with pytest.raises(Refused, match="cannot be shown"):
        make_proof(
            video, VideoText("b", "", ("vr", "train"), {"defaultAudioLanguage": "en", "categoryId": "1"}), "?", "why"
        )


@pytest.mark.parametrize("reason", ["a\u200bb", "one\ntwo", "\u202etxt", "a" + "\t" * 250])
def test_the_reason_is_plain(office: Office, reason: str) -> None:
    with pytest.raises(Refused, match="one plain sentence"):
        office.editor.edit_video(FILM, reason, nobody_leaves, title="New")
    assert office.desk.asked == []


def test_the_same_question_from_many_sides_at_once_is_asked_once(office: Office) -> None:
    def ask(_: int) -> None:
        with pytest.raises(Refused):
            office.editor.edit_video(FILM, "why", nobody_leaves, title="New")

    with ThreadPoolExecutor(12) as many:
        list(many.map(ask, range(25)))
    assert len(office.desk.asked) == 1


def test_many_at_once_do_not_get_past_the_limit(office: Office) -> None:
    office.desk.answer = Answer.YES

    def edit(i: int) -> bool:
        try:
            office.editor.edit_video(FILM, "why", nobody_leaves, title=f"Take {i}")
        except Refused:
            return False
        return True

    with ThreadPoolExecutor(12) as many:
        assert sum(many.map(edit, range(20))) == 3
    assert len(office.site.writes) == 3


def test_who_stops_waiting_for_a_turn_leaves(office: Office) -> None:
    class Gone(BaseException): ...

    def left() -> None:
        raise Gone

    with office.editor._turn(nobody_leaves), pytest.raises(Gone):
        office.editor.edit_video(FILM, "why", left, title="New")
    assert office.desk.asked == []


def test_a_lost_answer_does_not_make_a_change_unmade(office: Office) -> None:
    office.desk.answer = Answer.YES
    office.site.lose_the_answer = True
    done = office.editor.edit_video(FILM, "why", nobody_leaves, title="New")
    assert done.video.text.title == "New"
    assert office.events[-1] == "written"
    assert office.ledger.made_today() == 1


def test_only_changes_that_were_made_are_listed_and_undone(office: Office) -> None:
    office.desk.answer = Answer.YES
    done = office.editor.edit_video(FILM, "why", nobody_leaves, title="New")
    office.site.fail_with = Reply(403, {"error": {"message": "no"}})
    with pytest.raises(YouTubeError):
        office.editor.edit_video(FILM, "why", nobody_leaves, title="Never")
    assert [c.id for c in office.editor.changes(9)] == [done.change_id]


# --- What a second review broke (2026-12-24) -------------------------------------------------------------------------


@pytest.mark.parametrize("late", [1, 9])
def test_a_lost_answer_and_an_old_picture_do_not_make_a_change_unmade(office: Office, late: int) -> None:
    """YouTube took the change, its answer got lost, and it still shows the old text for a while."""
    office.desk.answer = Answer.YES
    office.desk.meanwhile = lambda: setattr(office.site, "late", late)
    office.site.lose_the_answer = True
    if late == 1:
        assert office.editor.edit_video(FILM, "why", nobody_leaves, title="New").video.text.title == "New"
    else:
        with pytest.raises(Refused, match="not clear whether YouTube took"):
            office.editor.edit_video(FILM, "why", nobody_leaves, title="New")
        assert office.events[-1] == "perhaps written"
    assert office.ledger.made_today() == 1
    assert len(office.editor.changes(9)) == 1


@pytest.mark.parametrize(("status", "end", "made"), [(400, "not written", 0), (503, "perhaps written", 1)])
def test_a_refusal_is_sure_and_trouble_at_youtube_is_not(office: Office, status: int, end: str, made: int) -> None:
    office.desk.answer = Answer.YES
    office.site.fail_with = Reply(status, {})
    with pytest.raises((Refused, YouTubeError)):
        office.editor.edit_video(FILM, "why", nobody_leaves, title="New")
    assert office.events[-1] == end
    assert office.ledger.made_today() == made


def test_a_change_that_cannot_be_read_back_is_said_to_be_made(office: Office) -> None:
    office.desk.answer = Answer.YES
    office.site.deaf = 1
    assert office.editor.edit_video(FILM, "why", nobody_leaves, title="New").video.text.title == "New"
    office.site.deaf = 99
    office.site.writes.clear()  # the reads before the next change are answered
    with pytest.raises(Refused, match="was written, but"):
        office.editor.edit_video(FILM, "why", nobody_leaves, title="Newer")
    assert office.events[-2:] == ["written", "not read back"]


def test_a_change_without_an_end_counts_and_can_be_undone(office: Office) -> None:
    """The computer went off after the change was sent."""

    class Off(BaseException): ...

    def off(_: object) -> None:
        raise Off

    office.desk.answer = Answer.YES
    office.site.garble = off
    with pytest.raises(Off):
        office.editor.edit_video(FILM, "why", nobody_leaves, title="New")
    assert office.events[-1] == "writing"
    assert office.ledger.made_today() == 1
    assert [c.after["title"] for c in office.editor.changes(9)] == ["New"]


def test_a_video_that_became_public_meanwhile_is_left_alone(office: Office) -> None:
    office.desk.answer = Answer.YES
    office.desk.meanwhile = lambda: office.site.videos[SECRET]["status"].update(privacyStatus="public")
    with pytest.raises(Refused, match="while the question was open"):
        office.editor.edit_video(SECRET, "why", nobody_leaves, title="New")
    assert office.site.writes == []


def test_endless_places_do_not_hold_up_the_others(office: Office, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("night_editor.editor.WAIT_FOR_A_TURN", 1)
    began = time.monotonic()
    for swaps in ((Swap("a", "ab" * 9000),), (Swap("a", "b"),) * 51, (Swap("", "b"),)):
        with (
            office.editor._turn(nobody_leaves),
            pytest.raises(Refused, match=r"at the most|empty"),
        ):  # refused before it waits
            office.editor.edit_video(FILM, "why", nobody_leaves, swaps=swaps)
    office.site.videos[FILM]["snippet"]["description"] = "\n".join(["ab" * 150] * 16)
    with pytest.raises(Refused, match="0 times"):
        office.editor.edit_video(FILM, "why", nobody_leaves, swaps=(Swap("ba" * 2400 + "x", "b"),))
    office.site.videos[FILM]["snippet"]["description"] = "a b c"
    with pytest.raises(Refused, match="far too long"):
        office.editor.edit_video(FILM, "why", nobody_leaves, swaps=tuple(Swap(c, "x" * 5000) for c in "abc"))
    assert time.monotonic() - began < 5
    assert office.desk.asked == []


def test_a_space_more_is_the_same_question(office: Office) -> None:
    for i in range(1, 9):
        space, lines = " " * i, "\n" * (1 + i)
        with pytest.raises(Refused):
            office.editor.edit_video(
                FILM, "why", nobody_leaves, title=f"New{space}film{space}", description=f"One.{space}{lines}Two."
            )
    assert len(office.desk.asked) == 1
    with pytest.raises(Refused):  # but one line instead of two is something a user may have asked for
        office.editor.edit_video(FILM, "why", nobody_leaves, title="New film", description="One. Two.")
    assert len(office.desk.asked) == 2


def test_waiting_calls_leave_room_for_reading(office: Office) -> None:
    go = threading.Event()

    def hold() -> None:
        go.wait(20)

    office.desk.meanwhile = hold

    def ask(_: int) -> str:
        with pytest.raises(Refused) as said:
            office.editor.edit_video(FILM, "why", nobody_leaves, title="New")
        return str(said.value)

    with ThreadPoolExecutor(30) as many:
        calls = [many.submit(ask, i) for i in range(30)]
        end = time.monotonic() + 15
        while sum(c.done() for c in calls) < 22 and time.monotonic() < end:
            time.sleep(0.01)
        turned_away = [c.result() for c in calls if c.done()]
        go.set()
    assert len(turned_away) == 22
    assert all("waiting already" in said for said in turned_away)


def test_a_long_reason_is_cut() -> None:
    old = VideoText("a", "", ())
    video = Video("x" * 11, "", "c", "", "public", old, 0, 0, 0)
    assert len(make_proof(video, VideoText("b", "", ()), "?", "word " * 200).reason) == 300
