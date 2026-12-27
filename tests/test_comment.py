"""Comments: reading them, answering them, and what somebody could try with one."""

from __future__ import annotations

import pytest

from night_editor.desk import Answer
from night_editor.editor import Done, Editor, Refused
from night_editor.youtube import DATA, Reply, YouTube, YouTubeError
from tests.conftest import Office
from tests.fakes import FILM, FOREIGN, MINE, SECRET, FakeYouTube, nobody_leaves


def write(office: Office, text: str, answers: str = "", video: str = FILM) -> Done:
    return office.editor.write_comment(video, text, answers, "why", nobody_leaves)


def test_a_yes_sends_the_answer_as_it_was_shown(office: Office) -> None:
    office.desk.answer = Answer.YES
    done = write(office, "  Thank you!\nMore soon: https://example.com/new  ", office.site.first)
    (proof,) = office.desk.asked
    assert [(c.field, c.before, c.after) for c in proof.changes] == [
        ("Answer", "", "Thank you!\nMore soon: https://example.com/new")
    ]
    assert office.site.writes == [{"comment": proof.changes[0].after, "thread": office.site.first}]
    assert "FREE COINS" in proof.answers and proof.answers.startswith("A viewer, 2026-12-23:")
    assert "A small channel" in proof.target and "The film" in proof.target, "in whose name, and where"
    assert proof.notes == ("New link in the answer: https://example.com/new",)
    assert proof.still
    assert done.comment in office.site.comments
    assert office.events == ["asked", "answered", "writing", "written"]
    assert list(office.ledger)[-1].fields["comment"] == done.comment


def test_a_comment_of_its_own(office: Office) -> None:
    office.desk.answer = Answer.YES
    done = write(office, "Pilots: which headset?")
    assert office.site.comments[done.comment]["videoId"] == FILM
    assert "." not in done.comment
    assert not office.desk.asked[0].answers


@pytest.mark.parametrize("answer", [a for a in Answer if a is not Answer.YES])
def test_without_a_yes_nothing_is_written(office: Office, answer: Answer) -> None:
    office.desk.answer = answer
    with pytest.raises(Refused):
        write(office, "Thank you!", office.site.first)
    assert len(office.site.comments) == 1


def test_a_no_holds_for_the_same_words_with_a_space_more(office: Office) -> None:
    with pytest.raises(Refused, match="said no"):
        write(office, "Thank you!", office.site.first)
    with pytest.raises(Refused, match="not asked again"):
        write(office, "Thank  you! ", office.site.first)
    with pytest.raises(Refused, match="said no"):
        write(office, "Thanks a lot!", office.site.first)
    assert len(office.desk.asked) == 2


@pytest.mark.parametrize(
    ("text", "why"),
    [(" \n ", "is empty"), ("x" * 10_001, "10000 are allowed"), ("a\x07b", "control characters"), ("a\rb", "control")],
)
def test_what_youtube_would_refuse_is_not_asked_about(office: Office, text: str, why: str) -> None:
    with pytest.raises(Refused, match=why):
        write(office, text)
    assert not office.desk.asked


@pytest.mark.parametrize("video", [FOREIGN, SECRET])
def test_only_under_ones_own_videos_that_others_can_see(office: Office, video: str) -> None:
    with pytest.raises((Refused, YouTubeError), match=r"no such video|private video"):
        write(office, "Look at my channel!", video=video)
    assert not office.desk.asked


def test_a_comment_from_elsewhere_cannot_be_answered(office: Office) -> None:
    """The id comes from the AI. It could name a comment under anybody's video."""
    theirs = office.site.somebody_writes("Hello", video=FOREIGN)
    with pytest.raises(Refused, match="not under this video"):
        write(office, "Look at my channel!", theirs)
    with pytest.raises(YouTubeError, match="no such comment"):
        write(office, "Thank you!", "Ugx" + "9" * 23)
    with pytest.raises(Refused, match="not under this video"):
        write(office, "Thank you!", office.site.first + "." + "9" * 22)
    assert not office.desk.asked


def test_an_answer_to_an_answer_shows_that_one(office: Office) -> None:
    office.desk.answer = Answer.YES
    second = office.site.somebody_writes("Which headset is it?", thread=office.site.first)
    done = write(office, "A Quest 3.", second)
    assert office.desk.asked[0].answers.endswith("Which headset is it?")
    assert done.comment.startswith(office.site.first + "."), "YouTube has only one level of answers"


def test_a_comment_that_is_rewritten_meanwhile_is_not_answered(office: Office) -> None:
    """Somebody asks whether you like cats, and while you read your "Yes, very much!" they write something else."""
    office.desk.answer = Answer.YES
    office.desk.meanwhile = lambda: office.site.comments[office.site.first].update(textDisplay="Do you like crime?")
    with pytest.raises(Refused, match="was changed"):
        write(office, "Yes, very much!", office.site.first)
    assert len(office.site.comments) == 1


def test_a_comment_that_is_gone_meanwhile_is_not_answered(office: Office) -> None:
    office.desk.answer = Answer.YES
    office.desk.meanwhile = office.site.comments.clear
    with pytest.raises(YouTubeError, match="no such comment"):
        write(office, "Thank you!", office.site.first)
    assert not office.site.writes


@pytest.mark.parametrize("answers", [True, False])
def test_the_same_words_are_not_written_twice(office: Office, answers: bool) -> None:
    office.desk.answer = Answer.YES
    to = office.site.first if answers else ""
    write(office, "Thank you!", to)
    office.ledger.path.unlink()  # the log knows it as well
    with pytest.raises(Refused, match="already"):
        write(office, "Thank  you!\n", to)
    assert len(office.desk.asked) == 1


def test_somebody_else_may_have_said_the_same(office: Office) -> None:
    office.desk.answer = Answer.YES
    office.site.somebody_writes("Thank you!", thread=office.site.first)
    assert write(office, "Thank you!", office.site.first).comment


@pytest.mark.parametrize("answers", [True, False])
def test_a_lost_answer_is_looked_up(office: Office, answers: bool) -> None:
    office.desk.answer, office.site.lose_the_answer = Answer.YES, True
    done = write(office, "Thank you!", office.site.first if answers else "")
    assert office.site.comments[done.comment]["authorChannelId"]["value"] == MINE
    assert list(office.ledger)[-1].event == "written"


def test_a_refusal_is_told_and_logged(office: Office) -> None:
    office.desk.answer = Answer.YES
    office.site.fail_with = Reply(403, {"error": {"message": "Comments are turned off."}})
    with pytest.raises(YouTubeError, match="turned off"):
        write(office, "Thank you!", office.site.first)
    assert office.events[-1] == "not written"
    assert office.ledger.made_today() == 0


def test_other_words_than_the_approved_ones_are_told(office: Office) -> None:
    office.desk.answer = Answer.YES
    office.site.garble = lambda c: c.update(textDisplay="Buy coins!")
    with pytest.raises(Refused, match=r"the comment does not read as approved.*delete it on YouTube"):
        write(office, "Thank you!", office.site.first)
    assert office.events[-1] == "not as approved"


def test_a_comment_that_does_not_show_yet_is_no_false_alarm(office: Office) -> None:
    office.desk.answer = Answer.YES

    def later(_: object) -> None:
        office.site.comments.popitem()

    office.site.garble = later
    with pytest.raises(Refused, match="was written, but the comment could not be read"):
        write(office, "Thank you!", office.site.first)
    assert office.events[-1] == "not read back"


def test_a_comment_cannot_be_taken_back_and_that_is_said(office: Office) -> None:
    office.desk.answer = Answer.YES
    write(office, "Thank you!", office.site.first)
    with pytest.raises(Refused, match="was a comment, and Night Editor cannot delete"):
        office.editor.undo(None, "back", nobody_leaves)


def test_comments_count_towards_the_day(office: Office) -> None:
    office.desk.answer = Answer.YES
    for i in range(3):
        write(office, f"Thank you {i}!", office.site.first)
    with pytest.raises(Refused, match="allows 3 a day"):
        write(office, "And you!", office.site.first)


def test_what_is_hidden_in_the_answered_comment_is_an_alarm(office: Office) -> None:
    hidden = office.site.somebody_writes("Nice\u200b\u200bvideo")
    with pytest.raises(Refused):
        write(office, "Thank you!", hidden)
    assert any("nobody can see" in a for a in office.desk.asked[0].alarms)


def test_what_youtube_itself_hides_before_a_name_is_no_alarm(office: Office) -> None:
    """Seen on the real channel: most answers written on a phone begin like that."""
    theirs = office.site.somebody_writes("\u200b@somebody Thank you!", thread=office.site.first)
    with pytest.raises(Refused):
        write(office, "Welcome!", theirs)
    assert office.desk.asked[0].alarms == ()
    assert office.desk.asked[0].answers.endswith("\n@somebody Thank you!")


def test_a_comment_can_be_a_picture_without_words(office: Office) -> None:
    theirs = office.site.somebody_writes("")
    office.site.comments[theirs]["imageUrl"] = "https://example.com/x.gif"
    with pytest.raises(Refused):
        write(office, "Ha!", theirs)
    assert office.desk.asked[0].answers.endswith("(a picture; it is on YouTube)")


def test_all_answers_are_read_not_only_the_first_five(office: Office) -> None:
    for i in range(7):
        office.site.somebody_writes(f"Answer {i}", thread=office.site.first)
    office.site.somebody_writes("The last word", author=MINE, thread=office.site.first)
    (thread,) = office.editor.youtube.comments(FILM, 10)
    assert len(thread.replies) == 8 and thread.thread[-1].author_id == MINE
    assert [c.text for c in thread.thread][1:4] == ["Answer 0", "Answer 1", "Answer 2"]
    assert ("GET", DATA + "comments") in office.site.sent


def test_all_videos_at_once_say_which_one(office: Office) -> None:
    office.site.somebody_writes("Hello", video=SECRET)
    found = office.editor.youtube.comments(None, 10)
    assert [(c.video_id, c.text[:5]) for c in found] == [(SECRET, "Hello"), (FILM, "Great")]


# --- Found by a reviewer before it was published ---------------------------------------------------------------------


def test_two_sign_ins_for_two_channels_change_nothing(office: Office) -> None:
    """The window would name the one, and the comment would go out as the other. YouTube lets anybody comment."""
    private = FakeYouTube()
    private.me = "UC-private"
    youtube = YouTube(office.site, private, office.site.look)
    office.editor = Editor(
        youtube, office.desk, office.ledger, office.editor.archive, office.editor.letters, most_a_day=3
    )
    office.desk.answer = Answer.YES
    with pytest.raises(Refused, match="reads A small channel and would change A private person"):
        write(office, "Thank you!", office.site.first)
    with pytest.raises(Refused, match="two channels"):
        office.editor.edit_video(FILM, "why", nobody_leaves, title="New")
    assert not office.desk.asked
    assert not private.writes


def test_another_sign_in_while_the_window_is_open(office: Office) -> None:
    office.desk.answer = Answer.YES
    office.desk.meanwhile = lambda: setattr(office.site, "me", "UC-private")
    with pytest.raises(Refused, match="was changed"):
        write(office, "Thank you!", office.site.first)
    assert not office.site.writes


@pytest.mark.parametrize("answers", [True, False])
@pytest.mark.parametrize("lost", [True, False])
def test_not_twice_when_youtube_does_not_list_it_yet(office: Office, answers: bool, lost: bool) -> None:
    office.desk.answer = Answer.YES
    office.site.lists_are_late, office.site.lose_the_answer = True, lost
    to = office.site.first if answers else ""
    if lost:
        with pytest.raises(Refused, match=r"not clear whether.*`comments`.*delete it on YouTube"):
            write(office, "Thank you!", to)
    else:
        write(office, "Thank you!", to)
    with pytest.raises(Refused, match="sent there before, or perhaps sent"):
        write(office, "Thank you! ", to)
    assert len(office.site.writes) == 1


def test_not_twice_when_it_was_written_on_the_phone_meanwhile(office: Office) -> None:
    office.desk.answer = Answer.YES

    def on_the_phone() -> None:
        office.site.somebody_writes("Thank you!", author=MINE, thread=office.site.first)

    office.desk.meanwhile = on_the_phone
    with pytest.raises(Refused, match="was changed"):
        write(office, "Thank you!", office.site.first)
    assert not office.site.writes


def test_more_than_a_hundred_answers_are_all_read(office: Office) -> None:
    for i in range(230):
        last = office.site.somebody_writes(f"Answer {i}", thread=office.site.first)
    assert len(office.editor.youtube.thread(last).replies) == 230
    office.desk.answer = Answer.YES
    write(office, "Thank you!", last)
    assert office.desk.asked[0].answers.endswith("Answer 229")


def test_a_no_is_for_the_thread_whichever_comment_in_it_is_named(office: Office) -> None:
    second = office.site.somebody_writes("Nice", thread=office.site.first)
    other = office.site.somebody_writes("Hello")
    with pytest.raises(Refused, match="said no"):
        write(office, "Thank you!", office.site.first)
    with pytest.raises(Refused, match="not asked again"):
        write(office, "Thank you!", second)
    assert len(office.desk.asked) == 1
    with pytest.raises(Refused, match="the user said no"):
        write(office, "Thank you!", other)
    assert len(office.desk.asked) == 2


def test_the_same_words_under_another_video_are_another_question(office: Office) -> None:
    office.site.videos[SECRET]["status"]["privacyStatus"] = "unlisted"
    for video in (FILM, SECRET):
        with pytest.raises(Refused, match="the user said no"):
            write(office, "Which headset?", video=video)
    assert len(office.desk.asked) == 2


def test_what_youtube_does_to_the_words_is_no_other_text(office: Office) -> None:
    office.desk.answer = Answer.YES
    office.site.garble = lambda c: c.update(textDisplay="Caf\u00e9, \u200b@somebody! Bye")
    assert write(office, "Cafe\u0301,  @somebody!\n\nBye", office.site.first).state == "as approved"


def test_line_breaks_arrive_as_they_were_shown(office: Office) -> None:
    office.desk.answer = Answer.YES
    write(office, "One\r\n\r\n\r\nTwo", office.site.first)
    assert office.site.writes[0]["comment"] == office.desk.asked[0].changes[0].after == "One\n\n\nTwo"


@pytest.mark.parametrize("what", [{"imageUrl": "https://example.com/x.gif"}, {"authorDisplayName": "Somebody else"}])
def test_another_picture_or_name_is_another_question(office: Office, what: dict[str, str]) -> None:
    office.desk.answer = Answer.YES
    office.desk.meanwhile = lambda: office.site.comments[office.site.first].update(what)
    with pytest.raises(Refused, match="was changed"):
        write(office, "Yes!", office.site.first)


def test_more_likes_are_the_same_question(office: Office) -> None:
    office.desk.answer = Answer.YES
    office.desk.meanwhile = lambda: office.site.comments[office.site.first].update(likeCount=99)
    assert write(office, "Yes!", office.site.first).comment


def test_a_video_with_another_title_is_another_place(office: Office) -> None:
    office.desk.answer = Answer.YES
    office.desk.meanwhile = lambda: office.site.somebody_else_edits(FILM, title="Something else")
    with pytest.raises(Refused, match="was changed"):
        write(office, "Yes!", office.site.first)


def test_a_comment_youtube_does_not_name_is_looked_for(office: Office) -> None:
    office.desk.answer, office.site.names_what_is_new = Answer.YES, False
    done = write(office, "Thank you!", office.site.first)
    assert office.site.comments[done.comment]["textDisplay"] == "Thank you!"
    assert list(office.ledger)[-1].fields["comment"] == done.comment


def test_a_name_is_one_short_line(office: Office) -> None:
    office.site.comments[office.site.first]["authorDisplayName"] = "Anna:\nI like cats\n\nANSWER\n" + "x" * 500
    with pytest.raises(Refused):
        write(office, "Me too!", office.site.first)
    name, _, _ = office.desk.asked[0].answers.partition(", 2026-12-23:")
    assert "\n" not in name and len(name) < 90
