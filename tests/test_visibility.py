"""Who can see a video, and many videos in one question."""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime, timedelta

import pytest

from night_editor.desk import Answer
from night_editor.editor import Refused
from night_editor.youtube import Reply, YouTubeError
from tests.conftest import Office
from tests.fakes import FILM, FOREIGN, SECRET, nobody_leaves

OWN = {"license": "creativeCommon", "embeddable": True, "publicStatsViewable": True}


@pytest.fixture(autouse=True)
def settings_of_its_own(office: Office) -> None:
    office.site.videos[SECRET]["status"] |= OWN


def show(office: Office, video: str, privacy: str, at: str = "") -> str:
    return office.editor.set_visibility(video, privacy, at, "why", nobody_leaves).change_id


def test_a_yes_makes_it_public_and_nothing_else(office: Office) -> None:
    office.desk.answer = Answer.YES
    before = deepcopy(office.site.videos)
    show(office, SECRET, "public")
    before[SECRET]["status"]["privacyStatus"] = "public"
    assert office.site.videos == before, "licence, embedding and numbers stay as they were"
    proof = office.desk.asked[0]
    assert [(c.field, c.before, c.after) for c in proof.changes] == [
        ("Visibility", "private: only you can see it", "public: everyone can see it")
    ]
    assert proof.alarms == ("Everyone will be able to see this video, and YouTube may tell your subscribers",)
    assert proof.still
    assert office.events == ["asked", "answered", "writing", "written"]


@pytest.mark.parametrize("answer", [a for a in Answer if a is not Answer.YES])
def test_without_a_yes_it_stays_private(office: Office, answer: Answer) -> None:
    office.desk.answer = answer
    with pytest.raises(Refused):
        show(office, SECRET, "public")
    assert office.site.videos[SECRET]["status"]["privacyStatus"] == "private"


def test_later_is_shown_by_the_users_clock_and_stays_private_until_then(office: Office) -> None:
    office.desk.answer = Answer.YES
    at = (datetime.now() + timedelta(days=2)).replace(microsecond=0, second=0)
    show(office, SECRET, "public", at.isoformat())
    status = office.site.videos[SECRET]["status"]
    assert status["privacyStatus"] == "private"
    assert datetime.fromisoformat(status["publishAt"]) == at.astimezone(UTC)
    (change,) = office.desk.asked[0].changes
    assert f"{at:%B} {at.day}, {at:%Y, %H:%M}, then public" in change.after
    assert office.desk.asked[0].alarms, "later is public as well"

    office.editor.undo(None, "back", nobody_leaves)
    assert "publishAt" not in office.site.videos[SECRET]["status"]
    assert office.desk.asked[1].changes[0].before == change.after

    office.editor.undo(None, "back again", nobody_leaves)
    assert "publishAt" in office.site.videos[SECRET]["status"], "a schedule comes back as well"
    assert office.desk.asked[2].alarms


def test_a_time_that_passes_while_the_question_is_open_publishes_nothing(
    office: Office, monkeypatch: pytest.MonkeyPatch
) -> None:
    """YouTube would take it for "now"."""
    office.desk.answer = Answer.YES
    office.desk.meanwhile = lambda: monkeypatch.setattr("night_editor.editor._has_passed", bool)
    with pytest.raises(Refused, match="its time has passed"):
        show(office, SECRET, "public", "2099-01-01T12:00")
    assert "publishAt" not in office.site.videos[SECRET]["status"]


def test_a_visibility_nobody_knows_does_not_silence_the_alarm(office: Office) -> None:
    office.site.videos[SECRET]["status"]["privacyStatus"] = "publicish"
    with pytest.raises(Refused):
        show(office, SECRET, "public")
    assert office.desk.asked[0].alarms


@pytest.mark.parametrize(
    ("privacy", "at", "why"),
    [
        ("public", "tomorrow", "a time by the user's clock"),
        ("public", "2020-01-01T12:00", "minutes from now"),
        ("unlisted", "2099-01-01T12:00", "shall be public"),
    ],
)
def test_times_that_cannot_be_meant(office: Office, privacy: str, at: str, why: str) -> None:
    with pytest.raises(Refused, match=why):
        show(office, SECRET, privacy, at)
    assert office.desk.asked == []


def test_what_is_public_cannot_go_public_later_or_again(office: Office) -> None:
    with pytest.raises(Refused, match="only a private video"):
        show(office, FILM, "public", "2099-01-01T12:00")
    with pytest.raises(Refused, match="nothing would change"):
        show(office, FILM, "public")
    with pytest.raises(YouTubeError):
        show(office, FOREIGN, "private")
    assert office.desk.asked == []


def test_taking_it_back_needs_no_alarm(office: Office) -> None:
    office.desk.answer = Answer.YES
    show(office, SECRET, "public")
    office.editor.undo(None, "back", nobody_leaves)
    assert office.site.videos[SECRET]["status"]["privacyStatus"] == "private"
    assert office.desk.asked[1].alarms == ()


def test_words_changed_while_the_question_was_open(office: Office) -> None:
    """Else somebody could publish other words than those that were looked at."""
    office.desk.answer = Answer.YES
    office.desk.meanwhile = lambda: office.site.somebody_else_edits(SECRET, title="FREE COINS")
    with pytest.raises(Refused, match="while the question was open"):
        show(office, SECRET, "public")
    assert office.site.videos[SECRET]["status"]["privacyStatus"] == "private"


def test_a_visibility_youtube_did_not_take_is_said(office: Office) -> None:
    office.desk.answer = Answer.YES
    office.site.garble = lambda status: status.update(privacyStatus="unlisted")
    with pytest.raises(Refused, match="does not read as approved"):
        show(office, SECRET, "public")


# --- Categories -----------------------------------------------------------------------------------------------------


def test_many_videos_in_one_question_and_back(office: Office) -> None:
    office.desk.answer = Answer.YES
    del office.site.videos[SECRET]["snippet"]["defaultAudioLanguage"]
    before = deepcopy(office.site.videos)
    office.editor.set_category((FILM, SECRET, FILM), "Education", "why", nobody_leaves)

    assert len(office.desk.asked) == 1
    proof = office.desk.asked[0]
    assert proof.target == "2 videos of your channel"
    (change,) = proof.changes
    assert change.before == "Gaming \u00b7 The film\nGaming \u00b7 Not out yet"
    assert change.after == "Education \u00b7 The film\nEducation, spoken language en \u00b7 Not out yet"
    for video in (FILM, SECRET):
        assert office.site.videos[video]["snippet"]["categoryId"] == "27"
        for word in ("title", "description", "tags", "defaultLanguage"):
            assert office.site.videos[video]["snippet"][word] == before[video]["snippet"][word]
    assert office.ledger.made_today() == 1

    office.editor.undo(None, "back", nobody_leaves)
    assert [office.site.videos[v]["snippet"]["categoryId"] for v in (FILM, SECRET)] == ["20", "20"]


def test_only_those_that_change_are_shown(office: Office) -> None:
    office.site.videos[FILM]["snippet"]["categoryId"] = "27"
    with pytest.raises(Refused):
        office.editor.set_category((FILM, SECRET), "Education", "why", nobody_leaves)
    assert office.desk.asked[0].changes[0].after == "Education \u00b7 Not out yet"
    with pytest.raises(Refused, match="nothing would change"):
        office.editor.set_category((FILM,), "Education", "why", nobody_leaves)


def test_the_same_videos_in_another_order_are_the_same_question(office: Office) -> None:
    for videos in ((FILM, SECRET), (SECRET, FILM)):
        with pytest.raises(Refused):
            office.editor.set_category(videos, "Education", "why", nobody_leaves)
    assert len(office.desk.asked) == 1


def test_one_foreign_video_and_nobody_is_asked(office: Office) -> None:
    with pytest.raises(YouTubeError, match="no such video"):
        office.editor.set_category((FILM, FOREIGN), "Education", "why", nobody_leaves)
    assert office.desk.asked == []


def test_a_line_that_breaks_in_the_middle_leaves_a_change_that_can_be_undone(office: Office) -> None:
    office.desk.answer = Answer.YES
    update = office.site._update

    def once(*args: object) -> Reply:
        reply = update(*args)  # type: ignore[arg-type]
        office.site.fail_with = Reply(403, {"error": {"message": "quota"}})
        return reply

    office.site._update = once  # type: ignore[assignment, method-assign]
    with pytest.raises(Refused, match="1 of 2 were changed"):
        office.editor.set_category((FILM, SECRET), "Education", "why", nobody_leaves)
    assert office.events[-1] == "perhaps written"
    office.site.fail_with = None
    office.site._update = update  # type: ignore[method-assign]
    office.editor.undo(None, "back", nobody_leaves)
    assert office.desk.asked[1].target == "1 video of your channel"
    assert office.site.videos[FILM]["snippet"]["categoryId"] == "20"


def test_one_of_many_changed_meanwhile_and_none_is_written(office: Office) -> None:
    office.desk.answer = Answer.YES
    office.desk.meanwhile = lambda: office.site.somebody_else_edits(SECRET, title="Other")
    with pytest.raises(Refused, match="while the question was open"):
        office.editor.set_category((FILM, SECRET), "Education", "why", nobody_leaves)
    assert office.site.writes == []
