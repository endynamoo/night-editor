"""What was dealt with stays away, and what was not comes back. Nobody is asked twice about the same comment."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from night_editor.comment import Comment
from night_editor.desk import Answer
from night_editor.inbox import FETCHED_MOST, Inbox
from night_editor.letters import KEPT, STALE, Letters, LettersError
from night_editor.server import build
from night_editor.youtube import DATA, Reply, YouTube
from tests.conftest import Office
from tests.fakes import FILM, MINE, SECRET, nobody_leaves

pytestmark = pytest.mark.anyio

A_COMMENT = Comment("Ugx" + "1" * 23, "A viewer", "UC-viewer", "2026-12-23T09:00:00Z", 0, "Nice")


@pytest.fixture
async def client(office: Office) -> AsyncIterator[Client]:
    async with Client(build(office.editor), raise_exceptions=True) as c:
        yield c


async def look(client: Client, **how: Any) -> dict[str, Any]:
    got = (await client.call_tool("comments", how)).structured_content
    assert isinstance(got, dict)
    return got


async def ids(client: Client, **how: Any) -> list[str]:
    return [c["id"] for c in (await look(client, **how))["comments"]]


async def put_away(client: Client, *comments: str, days: int = 0) -> dict[str, Any]:
    wish = {"comments": list(comments), "reason": "Only a thank you", "later_days": days}
    result = await client.call_tool("comment_done", wish)
    assert not result.is_error and isinstance(result.structured_content, dict)
    return result.structured_content


async def answer(client: Client, office: Office, said: Answer, to: str, text: str = "Thank you!") -> str:
    office.desk.answer = said
    wish = {"video_id": FILM, "text": text, "answers": to, "reason": "They liked it"}
    result = await client.call_tool("comment_write", wish)
    assert result.is_error is (said is not Answer.YES or not office.site.writes)
    return str(result.content[0].text)  # type: ignore[union-attr]


def an_inbox(office: Office) -> Inbox:
    return Inbox(office.editor.youtube, office.editor.letters, office.editor.answers_sent)


def another_inbox(office: Office) -> Inbox:
    """That of another session."""
    return Inbox(office.editor.youtube, Letters(office.editor.letters.path), office.editor.answers_sent)


async def put_all_away(client: Client, days: int = 0) -> None:
    """Whatever is shown as waiting."""
    for thread in (await look(client))["comments"]:
        waiting = [c["id"] for c in (thread, *thread.get("replies", ())) if "waiting" in c]
        await put_away(client, *waiting, days=days)


def many_answers(office: Office, thread: str) -> None:
    """More than YouTube sends along with a thread."""
    for i in range(7):
        office.site.somebody_writes(f"Answer {i}", thread=thread)


def moved_on(office: Office, days: float) -> None:
    now = datetime.now(UTC) + timedelta(days=days)
    office.editor.letters.now = lambda: now


# --- The list of issue #8 --------------------------------------------------------------------------------------------


async def test_a_thanks_can_be_closed_and_stays_closed(client: Client, office: Office) -> None:
    office.site.somebody_writes("Which headset?", thread=office.site.first)
    office.site.somebody_writes("A Quest 3", thread=office.site.first, author=MINE)
    thanks = office.site.somebody_writes("Thanks!", thread=office.site.first)
    (one,) = (await look(client))["comments"]
    assert "waiting" not in one, "what stood before the channel's own answer is answered"
    assert [(r["text"], r.get("waiting")) for r in one["replies"]] == [
        ("Which headset?", None),
        ("A Quest 3", None),
        ("Thanks!", "new"),
    ]
    assert await put_away(client, thanks) == {"put_away": 1}
    got = await look(client)
    assert (got["comments"], got["dealt_with"]) == ([], {"done": 1})
    another_session = build(type(office.editor)(**parts(office)))
    async with Client(another_session, raise_exceptions=True) as other:
        assert await ids(other) == []
    entry = list(office.ledger)[-1]
    assert (entry.event, entry.fields["state"], entry.fields["why"]) == ("put away", "done", "Only a thank you")


def parts(office: Office) -> dict[str, Any]:
    e = office.editor
    return {
        "youtube": e.youtube,
        "desk": office.desk,
        "ledger": office.ledger,
        "archive": e.archive,
        "letters": Letters(e.letters.path),
        "most_a_day": 3,
    }


async def test_needs_no_answer_closes_and_not_this_text_does_not(client: Client, office: Office) -> None:
    second = office.site.somebody_writes("Nice!")
    assert await ids(client) == [second, office.site.first]
    assert "the user said no." in await answer(client, office, Answer.NO, second)
    assert await ids(client) == [second, office.site.first]
    assert "needs no answer" in await answer(client, office, Answer.DONE, second, "Thanks a lot!")
    assert await ids(client) == [office.site.first]
    asked = len(office.desk.asked)
    assert "not asked again" in await answer(client, office, Answer.YES, second, "Other words!")
    assert len(office.desk.asked) == asked


async def test_an_answer_written_by_hand_is_noticed(client: Client, office: Office) -> None:
    assert await ids(client) == [office.site.first]
    office.site.somebody_writes("Thank you!", thread=office.site.first, author=MINE)
    got = await look(client)
    assert (got["comments"], got["dealt_with"]) == ([], {"answered": 1})


async def test_an_answer_by_hand_among_many_is_noticed_too(client: Client, office: Office) -> None:
    many_answers(office, office.site.first)
    assert len(await ids(client)) == 1
    office.site.somebody_writes("Thank you all!", thread=office.site.first, author=MINE)
    assert await ids(client) == []


@pytest.mark.parametrize("closed_by", ["answer", "hand", "tool"])
async def test_somebody_who_writes_again_brings_it_back(client: Client, office: Office, closed_by: str) -> None:
    await ids(client)
    if closed_by == "answer":
        await answer(client, office, Answer.YES, office.site.first)
    elif closed_by == "hand":
        office.site.somebody_writes("Thank you!", thread=office.site.first, author=MINE)
    else:
        await put_away(client, office.site.first)
    assert await ids(client) == []
    office.site.somebody_writes("And which game is it?", thread=office.site.first)
    (one,) = (await look(client))["comments"]
    assert one["replies"][-1]["waiting"] == "new" and "waiting" not in one
    assert [r["text"] for r in one["replies"]][-1] == "And which game is it?"


async def test_a_question_in_a_thread_far_down_is_found(client: Client, office: Office) -> None:
    for i in range(250):
        other = office.site.somebody_writes(f"Comment {i}")
        office.site.somebody_writes("Thank you!", thread=other, author=MINE)
    await answer(client, office, Answer.YES, office.site.first)
    assert await ids(client) == []
    late = office.site.somebody_writes("One more question", thread=office.site.first)
    got = await look(client)
    assert [c["id"] for c in got["comments"]] == [office.site.first]
    assert got["comments"][0]["replies"][-1]["id"] == late
    assert got["dealt_with"] == {"answered": 250}


async def test_two_sessions_at_once(office: Office) -> None:
    """Whatever the one has put away while the other was looking stays put away."""
    comments = [office.site.somebody_writes(f"Nice {i}") for i in range(20)]
    letters = [Letters(office.editor.letters.path) for _ in range(4)]
    looks = [office.editor.youtube.comments(None, 50) for _ in letters]
    trouble: list[BaseException] = []

    def work(own: Letters, threads: list[Any], mine: list[str]) -> None:
        try:
            for one in mine:
                memory = own.recall()
                found = [memory.sort(thread, MINE) for thread in threads]
                own.keep(memory, found, {t.id for t in threads}, memory.now)
                assert own.put_away([one]) == [one]
        except BaseException as error:
            trouble.append(error)

    threads = [
        threading.Thread(target=work, args=(own, found, comments[i::4]))
        for i, (own, found) in enumerate(zip(letters, looks, strict=True))
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert trouble == []
    memory = letters[0].recall()
    assert {memory.sort(t, MINE).state for t in looks[0] if t.id in comments} == {"done"}


@pytest.mark.parametrize("what", ["no database", "damaged", "a folder", "from the future"])
async def test_without_a_memory_everything_works(client: Client, office: Office, what: str) -> None:
    path = office.editor.letters.path
    for i in range(300):
        office.site.somebody_writes(f"Nice {i}")
    if what == "no database":
        path.write_bytes(b"This is no database, but it is long enough to be looked at closely." * 20)
    elif what == "a folder":
        path.mkdir()
    else:
        await look(client, many=100)
        if what == "damaged":
            data = bytearray(path.read_bytes())
            data[4096:12288] = b"\x5a" * 8192
            path.write_bytes(data)
        else:
            with sqlite3.connect(path) as base:
                base.execute("PRAGMA user_version = 99")
            base.close()
    got = await look(client)
    assert len(got["comments"]) == 20 and got["left_out"] == 281
    healed = what in {"no database", "damaged"}
    assert ("memory" in got) is not healed
    last = next(reversed(office.site.comments))
    assert "needs no answer" in await answer(client, office, Answer.DONE, last)
    await answer(client, office, Answer.YES, office.site.first)
    assert len(office.site.writes) == 1
    if not healed:
        wish = {"comments": [office.site.first], "reason": "why"}
        result = await client.call_tool("comment_done", wish)
        assert result.is_error and "memory of comments" in result.content[0].text  # type: ignore[union-attr]


async def test_the_file_says_nothing_about_anybody(client: Client, office: Office) -> None:
    office.site.somebody_writes("Which headset is it?", thread=office.site.first)
    await look(client)
    await answer(client, office, Answer.YES, office.site.first, "A Quest 3")
    await put_away(client, office.site.first)
    raw = office.editor.letters.path.read_bytes()
    for word in (b"viewer", b"headset", b"COINS", b"Quest", b"channel", FILM.encode()):
        assert word not in raw
    assert office.site.first.encode() in raw


async def test_nothing_is_kept_for_longer_than_youtube_allows(client: Client, office: Office) -> None:
    gone = office.site.somebody_writes("Will be deleted")
    await look(client)
    await put_away(client, office.site.first, gone)
    del office.site.comments[gone]
    moved_on(office, 20)
    assert await ids(client) == []
    moved_on(office, 40)
    assert await ids(client) == [], "it was looked up again 20 days ago"
    raw = office.editor.letters.path.read_bytes()
    memory = office.editor.letters.recall()
    assert set(memory.threads) == set(memory.letters) == {office.site.first}
    assert gone.encode() not in raw, "not even in what is left over in the file"


async def test_after_a_long_pause_nobody_is_flooded(client: Client, office: Office) -> None:
    """What is older than the last look was dealt with, or nobody wanted to. What came since is new."""
    moved_on(office, 0)
    await look(client)
    await put_away(client, office.site.first)
    moved_on(office, KEPT.days + 5)
    office.editor.letters.recall()  # a look that breaks off here must not take the mark with it
    later = office.site.somebody_writes("Is there news?")
    office.site.comments[later]["publishedAt"] = "2099-01-01T00:00:00Z"
    got = await look(client)
    assert [c["id"] for c in got["comments"]] == [later]
    assert got["dealt_with"] == {"old": 1}
    assert set(await ids(client, everything=True)) == {later, office.site.first}


# --- What else can happen --------------------------------------------------------------------------------------------


async def test_later_comes_back_by_itself(client: Client, office: Office) -> None:
    await look(client)
    await put_away(client, office.site.first, days=3)
    got = await look(client)
    assert (got["comments"], got["dealt_with"]) == ([], {"later": 1})
    moved_on(office, 4)
    (one,) = (await look(client))["comments"]
    assert one["waiting"] == "open"
    assert list(office.ledger)[-1].fields["until"]


async def test_a_long_thread_comes_back_with_a_new_answer(client: Client, office: Office) -> None:
    many_answers(office, office.site.first)
    await put_all_away(client)
    assert await ids(client) == [] == await ids(client)
    office.site.somebody_writes("Is it free?", thread=office.site.first)
    (one,) = (await look(client))["comments"]
    assert [r["text"] for r in one["replies"] if "waiting" in r] == ["Is it free?"]
    assert [r["text"] for r in one["replies"]] == ["Answer 5", "Answer 6", "Is it free?"], "a little of what was before"
    assert one["replies_left_out"] == 5


async def test_a_long_thread_comes_back_when_it_is_rewritten(client: Client, office: Office) -> None:
    many_answers(office, office.site.first)
    office.site.somebody_writes("Thank you all!", thread=office.site.first, author=MINE)
    assert await ids(client) == [] == await ids(client)
    office.site.somebody_rewrites(office.site.first, "Which headset do you use?")
    (one,) = (await look(client))["comments"]
    assert one["waiting"] == "new"
    assert one["replies"][-1]["text"] == "Thank you all!", "the AI sees that there was an answer"


async def test_a_long_thread_that_is_looked_at_is_not_forgotten(client: Client, office: Office) -> None:
    many_answers(office, office.site.first)
    await put_all_away(client)
    for days in (0, 20, 40, 60):
        moved_on(office, days)
        assert await ids(client) == []


async def test_first_later_and_then_done(client: Client, office: Office) -> None:
    await look(client)
    await put_away(client, office.site.first, days=3)
    assert await put_away(client, office.site.first) == {"put_away": 1}
    moved_on(office, 4)
    assert await ids(client) == []


async def test_who_wrote_last_comes_first(client: Client, office: Office) -> None:
    second = office.site.somebody_writes("Nice!")
    assert await ids(client) == [second, office.site.first]
    office.site.somebody_writes("Still there?", thread=office.site.first)
    assert await ids(client) == [office.site.first, second]


async def test_later_comes_back_in_a_long_thread(client: Client, office: Office) -> None:
    many_answers(office, office.site.first)
    await put_all_away(client, days=3)
    assert await ids(client) == [] == await ids(client)
    moved_on(office, 4)
    assert await ids(client) == [office.site.first]


async def test_a_rewritten_comment_is_a_new_one(client: Client, office: Office) -> None:
    await look(client)
    await put_away(client, office.site.first)
    office.site.somebody_rewrites(office.site.first, "Which headset do you use?")
    (one,) = (await look(client))["comments"]
    assert one["waiting"] == "new"


async def test_more_likes_or_spaces_are_no_new_comment(client: Client, office: Office) -> None:
    await look(client)
    await put_away(client, office.site.first)
    comment = office.site.comments[office.site.first]
    comment.update(likeCount=90, textDisplay=comment["textDisplay"] + "  ", authorDisplayName="@other")
    assert await ids(client) == []


async def test_what_was_not_shown_cannot_be_put_away(client: Client, office: Office) -> None:
    await look(client)
    unseen = office.site.somebody_writes("Is it free?", thread=office.site.first)
    never = office.site.somebody_writes("Hello?")
    assert await put_away(client, office.site.first, unseen, never) == {"put_away": 1, "never_shown": [unseen, never]}
    got = await look(client)
    assert [c["id"] for c in got["comments"]] == [never, office.site.first]
    assert got["comments"][1]["replies"][-1] | {"at": ""} == {
        "id": unseen,
        "author": "A viewer",
        "at": "",
        "text": "Is it free?",
        "waiting": "new",
    }


async def test_who_writes_while_the_window_is_open_is_not_overlooked(client: Client, office: Office) -> None:
    """The answer is the last word then, but it was not meant for them, and nobody has seen theirs."""
    await look(client)

    def somebody() -> None:
        office.site.somebody_writes("Is it free?", thread=office.site.first)

    office.desk.meanwhile = somebody
    await answer(client, office, Answer.YES, office.site.first)
    assert len(office.site.writes) == 1
    (one,) = (await look(client))["comments"]
    assert [r["text"] for r in one["replies"] if "waiting" in r] == ["Is it free?"]
    office.site.somebody_writes("It is!", thread=office.site.first, author=MINE)
    assert await ids(client) == []


async def test_a_word_by_hand_is_for_the_whole_thread(client: Client, office: Office) -> None:
    office.site.somebody_writes("Great!", thread=office.site.first)
    await look(client)
    office.site.somebody_writes("Thank you both!", thread=office.site.first, author=MINE)
    assert await ids(client) == []


async def test_a_flood_in_one_thread_comes_piece_by_piece(client: Client, office: Office) -> None:
    for i in range(25):
        office.site.somebody_writes(f"Spam {i}", thread=office.site.first)
    seen: list[str] = []
    for left in (15, 5, 0):
        (one,) = (await look(client))["comments"]
        assert len(one["replies"]) <= 10 and one.get("waiting_left_out", 0) == left
        seen += [r["text"] for r in one["replies"] if "waiting" in r]
        await put_all_away(client)
    assert sorted(seen) == sorted(f"Spam {i}" for i in range(25))
    assert await ids(client) == []


async def test_nothing_is_fetched_twice_for_nothing(client: Client, office: Office) -> None:
    for i in range(12):
        long = office.site.somebody_writes(f"Thread {i}")
        for j in range(6):
            office.site.somebody_writes(f"{j}", thread=long)
        office.site.somebody_writes("Thank you!", thread=long, author=MINE)
    await look(client)
    office.site.sent.clear()
    assert await ids(client) == [office.site.first]
    assert office.site.sent.count(("GET", DATA + "comments")) == 0
    assert office.site.sent.count(("GET", DATA + "commentThreads")) == 1


async def test_very_many_long_threads_take_more_than_one_look(client: Client, office: Office) -> None:
    for i in range(FETCHED_MOST + 5):
        long = office.site.somebody_writes(f"Thread {i}")
        for j in range(6):
            office.site.somebody_writes(f"{j}", thread=long)
        office.site.somebody_writes("Thank you!", thread=long, author=MINE)
    office.site.sent.clear()
    assert (await look(client))["not_looked_at_yet"] == 5
    assert office.site.sent.count(("GET", DATA + "comments")) == FETCHED_MOST
    assert "not_looked_at_yet" not in await look(client)


async def test_only_one_video(client: Client, office: Office) -> None:
    other = office.site.somebody_writes("Hello", video=SECRET)
    assert await ids(client, video_id=FILM) == [office.site.first]
    assert await ids(client) == [other, office.site.first]


async def test_the_channels_own_comment_waits_for_nobody(client: Client, office: Office) -> None:
    await put_all_away(client)
    office.site.somebody_writes("Which headset do you use?", author=MINE)
    got = await look(client)
    assert (got["comments"], got["dealt_with"]) == ([], {"done": 1})


async def test_a_like_is_told(client: Client, office: Office) -> None:
    office.site.comments[office.site.first]["viewerRating"] = "like"
    (one,) = (await look(client))["comments"]
    assert one["liked_by_user"] is True


def test_signing_out_forgets_it(tmp_path: Path) -> None:
    letters = Letters(tmp_path / "letters.db")
    letters.recall()
    assert letters.forget() is True and list(tmp_path.iterdir()) == []
    assert letters.forget() is False


def test_what_was_put_aside_goes_after_a_while_too(tmp_path: Path) -> None:
    path = tmp_path / "letters.db"
    path.write_bytes(b"no database" * 100)
    Letters(path).recall()
    aside = tmp_path / "letters.broken"
    assert aside.exists()
    Letters(path, lambda: datetime.now(UTC) + timedelta(days=31)).recall()
    assert not aside.exists()


def test_a_memory_that_is_held_by_somebody_is_not_thrown_away(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("night_editor.letters._BUSY", 0.05)
    letters = Letters(tmp_path / "letters.db")
    letters.recall()
    holder = sqlite3.connect(letters.path, isolation_level=None)
    holder.execute("BEGIN EXCLUSIVE")
    with pytest.raises(LettersError, match="locked"):
        letters.recall()
    holder.execute("COMMIT")
    holder.close()
    letters.recall()
    assert not (tmp_path / "letters.broken").exists()


# --- Found by a reviewer before it was published ---------------------------------------------------------------------


def waiting(got: dict[str, Any]) -> list[str]:
    """What the AI is told to look at, in all threads."""
    return [c["text"] for t in got["comments"] for c in (t, *t.get("replies", ())) if "waiting" in c]


@pytest.mark.parametrize("said", [Answer.YES, Answer.DONE])
async def test_one_comment_is_dealt_with_and_not_its_neighbour(client: Client, office: Office, said: Answer) -> None:
    question = office.site.somebody_writes("Which headset do you use?", thread=office.site.first)
    await look(client)
    await answer(client, office, said, office.site.first)
    assert waiting(await look(client)) == ["Which headset do you use?"]
    await answer(client, office, Answer.NO, question, "A Quest 3")
    assert waiting(await look(client)) == ["Which headset do you use?"], "a No is about the words"
    assert await put_away(client, office.site.first) == {"put_away": 1}, "it may be said twice"
    assert waiting(await look(client)) == ["Which headset do you use?"]


async def test_after_a_long_pause_nothing_unseen_is_taken_for_old(client: Client, office: Office) -> None:
    for i in range(59):
        office.site.somebody_writes(f"Comment {i}")
    first = await look(client)
    assert first["left_out"] == 40
    moved_on(office, KEPT.days + 1)
    unseen = next(i for i, c in office.site.comments.items() if c["textDisplay"] == "Comment 3")
    assert (await put_away(client, unseen))["never_shown"] == [unseen]
    left_out = {f"Comment {i}" for i in range(39)} | {office.site.comments[office.site.first]["textDisplay"]}
    assert left_out <= set(waiting(await look(client, many=100)))


async def test_later_comes_back_after_a_long_pause(client: Client, office: Office) -> None:
    await look(client)
    await put_away(client, office.site.first, days=30)
    moved_on(office, KEPT.days + 1)
    assert await ids(client) == [office.site.first]
    await put_away(client, office.site.first, days=3)
    office.site.somebody_writes("Hello")
    await look(client)
    moved_on(office, 2 * KEPT.days + 2)
    assert office.site.first in await ids(client)


def ask_while_open(office: Office) -> None:
    """Somebody writes while the window is open, and nobody has seen it."""
    asked: list[str] = []

    def somebody() -> None:
        if not asked:
            asked.append(office.site.somebody_writes("Is it free?", thread=office.site.first))

    office.desk.meanwhile = somebody


async def test_an_answer_that_is_listed_late_hides_nothing(client: Client, office: Office) -> None:
    await look(client)
    ask_while_open(office)
    office.site.lists_are_late = True
    await answer(client, office, Answer.YES, office.site.first)
    assert waiting(await look(client)) == ["Is it free?"], "and the one that was answered does not come up again"
    office.site._not_listed.clear()
    assert waiting(await look(client)) == ["Is it free?"]


@pytest.mark.parametrize("looks", [True, False])
@pytest.mark.parametrize("arrives", [True, False])
async def test_an_answer_that_was_perhaps_written(client: Client, office: Office, arrives: bool, looks: bool) -> None:
    ask_while_open(office)
    office.site.lists_are_late = office.site.lose_the_answer = True
    office.desk.answer = Answer.YES
    wish = {"video_id": FILM, "text": "Thank you!", "answers": office.site.first, "reason": "They liked it"}
    result = await client.call_tool("comment_write", wish)
    assert result.is_error and "not clear whether" in result.content[0].text  # type: ignore[union-attr]
    if looks:
        assert waiting(await look(client)) == ["Is it free?"]
    if arrives:
        office.site._not_listed.clear()
    moved_on(office, 2)
    found = waiting(await look(client))
    assert found == (
        ["Is it free?"] if arrives else [office.site.comments[office.site.first]["textDisplay"], *found[1:]]
    )
    assert found[-1] == "Is it free?"


async def test_an_answer_youtube_refused_leaves_no_trace(client: Client, office: Office) -> None:
    await look(client)
    office.site.fail_with = Reply(403, {"error": {"message": "Comments are turned off."}})
    await answer(client, office, Answer.YES, office.site.first)
    assert len(await ids(client)) == 1
    office.site.somebody_writes("Hello", thread=office.site.first)
    office.site.somebody_writes("Thank you!", thread=office.site.first, author=MINE)
    assert await ids(client) == [], "the same words by hand are for the whole thread"


async def test_who_looks_while_an_answer_goes_out_sees_the_question(client: Client, office: Office) -> None:
    """Another session reads the channel after the answer was written, and before anybody could note that it was."""
    other = another_inbox(office)
    await look(client)
    ask_while_open(office)
    seen: list[list[str]] = []

    def another_session(_: dict[str, Any]) -> None:
        look = other.waiting(None)
        seen.append([c.text for s in look.open for c in s.open])
        assert other.was_shown(look, {c.id for s in look.open for c in s.open}) == ""

    office.site.garble = another_session
    await answer(client, office, Answer.YES, office.site.first)
    assert seen == [["Is it free?"]]
    assert waiting(await look(client)) == ["Is it free?"]


async def test_what_is_put_away_while_another_session_looks_stays_away(client: Client, office: Office) -> None:
    await look(client)
    other = another_inbox(office)
    slow = other.waiting(None)
    await put_away(client, office.site.first)
    assert other.was_shown(slow, {office.site.first}) == ""
    assert await ids(client) == []


async def test_later_holds_against_another_session(client: Client, office: Office) -> None:
    many_answers(office, office.site.first)
    await put_all_away(client)
    other = another_inbox(office)
    slow = other.waiting(None)
    await put_away(client, office.site.first, days=3)
    assert other.was_shown(slow, set()) == ""
    moved_on(office, 4)
    assert await ids(client) == [office.site.first]


async def test_first_done_and_then_later(client: Client, office: Office) -> None:
    many_answers(office, office.site.first)
    await put_all_away(client)
    assert await ids(client) == []
    assert await put_away(client, office.site.first, days=3) == {"put_away": 1}
    assert await ids(client) == []
    moved_on(office, 4)
    assert await ids(client) == [office.site.first]


async def test_an_answer_that_goes_out_between_two_pages(
    client: Client, office: Office, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The memory was read before it was written, and the thread after it."""
    many_answers(office, office.site.first)
    await look(client)
    ask_while_open(office)
    office.desk.answer = Answer.YES
    fetch = YouTube.with_all_answers
    answered: list[bool] = []

    def slow(youtube: YouTube, thread: Comment) -> Comment:
        if not answered:
            answered.append(True)
            office.editor.write_comment(FILM, "Thank you!", office.site.first, "why", nobody_leaves)
        return fetch(youtube, thread)

    with monkeypatch.context() as patch:
        patch.setattr(YouTube, "with_all_answers", slow)
        assert "Is it free?" in waiting(await look(client))
    assert len(office.site.writes) == 1
    assert "Is it free?" in waiting(await look(client))


async def test_the_same_words_again_by_hand(client: Client, office: Office) -> None:
    await answer(client, office, Answer.YES, office.site.first, "Thank you!")
    office.site.somebody_writes("Great!", thread=office.site.first)
    assert waiting(await look(client)) == ["Great!"]
    office.site.somebody_writes("Thank you!", thread=office.site.first, author=MINE)
    assert await ids(client) == []


def test_a_slow_session_does_not_forget_what_a_faster_one_has_seen(office: Office) -> None:
    letters = office.editor.letters
    slow = another_inbox(office)
    before = slow.waiting(None)
    by_hand = office.site.somebody_writes("Thank you!", thread=office.site.first, author=MINE)
    fast = an_inbox(office)
    assert fast.was_shown(fast.waiting(None), set()) == ""
    assert slow.was_shown(before, {office.site.first}) == ""
    memory = letters.recall()
    assert memory.threads[office.site.first].ours == office.site.comments[by_hand]["publishedAt"]
    assert memory.letters[office.site.first].state == "answered"


async def test_a_like_while_the_window_is_open_changes_nothing(client: Client, office: Office) -> None:
    office.desk.meanwhile = lambda: office.site.comments[office.site.first].update(viewerRating="like")
    await answer(client, office, Answer.YES, office.site.first)
    assert len(office.site.writes) == 1


async def test_a_long_thread_is_read_again_now_and_then(client: Client, office: Office) -> None:
    """One answer deleted and one written: their number is the same."""
    many_answers(office, office.site.first)
    await put_all_away(client)
    assert await ids(client) == []
    last = [i for i in office.site.comments if i.startswith(f"{office.site.first}.")][-1]
    office.site.somebody_rewrites(last, "Which headset do you use?")
    office.site.sent.clear()
    moved_on(office, 3)
    assert await ids(client) == []
    assert ("GET", DATA + "comments") not in office.site.sent
    moved_on(office, STALE.days + 1)
    assert waiting(await look(client)) == ["Which headset do you use?"]


async def test_after_needs_no_answer_another_wording_is_another_question(client: Client, office: Office) -> None:
    await answer(client, office, Answer.DONE, office.site.first)
    office.site.somebody_rewrites(office.site.first, "Which headset do you use?")
    assert len(await ids(client)) == 1
    await answer(client, office, Answer.YES, office.site.first, "A Quest 3")
    assert len(office.site.writes) == 1


async def test_a_question_written_into_an_answered_comment(client: Client, office: Office) -> None:
    office.site.somebody_writes("Thank you!", thread=office.site.first, author=MINE)
    office.site.somebody_rewrites(office.site.first, "Which headset do you use?")
    assert waiting(await look(client)) == ["Which headset do you use?"]


@pytest.mark.parametrize("by_hand", [True, False])
async def test_an_answer_the_user_deletes_was_none(client: Client, office: Office, by_hand: bool) -> None:
    if by_hand:
        office.site.somebody_writes("Thank you!", thread=office.site.first, author=MINE)
    else:
        await answer(client, office, Answer.YES, office.site.first)
    assert await ids(client) == []
    office.site.comments.popitem()
    moved_on(office, 2)
    assert await ids(client) == [office.site.first]


async def test_more_threads_than_are_looked_through(
    client: Client, office: Office, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("night_editor.youtube.PAGES_MOST", 1)
    for i in range(99):
        office.site.somebody_writes(f"Comment {i}")
    assert "too_old_to_be_looked_at" not in await look(client)
    office.site.somebody_writes("One more")
    assert (await look(client))["too_old_to_be_looked_at"]


async def test_of_too_many_long_threads_each_has_its_turn(
    client: Client, office: Office, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("night_editor.inbox.FETCHED_MOST", 3)
    office.site.comments.clear()
    threads = {office.site.somebody_writes(f"Thread {i}") for i in range(7)}
    for thread in threads:
        many_answers(office, thread)
    for turn in range(3):
        seen: set[str] = set()
        for i in range(3):
            moved_on(office, turn + i / 100)
            seen |= set(await ids(client))
        assert seen == threads


@pytest.mark.parametrize("limit", ["night_editor.inbox.FETCHED_MOST", "night_editor.youtube.PAGES_MOST"])
async def test_what_was_not_even_looked_at_is_not_old_after_a_pause(
    client: Client, office: Office, monkeypatch: pytest.MonkeyPatch, limit: str
) -> None:
    many_answers(office, office.site.first)
    for i in range(100):
        long = office.site.somebody_writes(f"Thread {i}")
        if i > 97:
            many_answers(office, long)
    with monkeypatch.context() as patch:
        patch.setattr(limit, 1)
        first = await look(client, many=100)
        assert first.get("not_looked_at_yet") or first.get("too_old_to_be_looked_at")
        assert office.site.first not in [c["id"] for c in first["comments"]]
    moved_on(office, KEPT.days + 1)
    assert office.site.first in {s.thread.id for s in an_inbox(office).waiting(None).open}


async def test_hidden_characters_take_no_more_room_than_others(client: Client, office: Office) -> None:
    for _ in range(20):
        office.site.somebody_writes("\U000e0041" * 1400)
    assert len((await look(client, many=100))["comments"]) == 21


async def test_the_log_names_no_comment(client: Client, office: Office) -> None:
    await look(client)
    await answer(client, office, Answer.DONE, office.site.first)
    await put_away(client, office.site.first)
    assert office.site.first not in office.ledger.path.read_text(encoding="utf-8")
    assert list(office.ledger)[-1].fields["comments"] == 1
    before = len(list(office.ledger))
    assert await put_away(client, "Ugx" + "9" * 23) == {"put_away": 0, "never_shown": ["Ugx" + "9" * 23]}
    assert len(list(office.ledger)) == before, "nothing was put away"


async def test_with_a_broken_log_nothing_is_put_away(client: Client, office: Office) -> None:
    await look(client)
    office.ledger.path.write_text("{}\n", encoding="utf-8")
    result = await client.call_tool("comment_done", {"comments": [office.site.first], "reason": "why"})
    assert result.is_error and "log is broken" in result.content[0].text  # type: ignore[union-attr]
    assert await ids(client) == [office.site.first]


def test_of_two_that_find_it_broken_one_mends_it(tmp_path: Path) -> None:
    """The slower one must not put the new file aside, with what is in it already."""
    path = tmp_path / "letters.db"
    path.write_bytes(b"no database" * 100)
    slow, fast = Letters(path), Letters(path)
    fast.needs_no_answer(A_COMMENT)
    slow._mended().close()
    assert A_COMMENT.id in slow.recall().letters


def test_the_file_of_another_program_is_left_alone(tmp_path: Path) -> None:
    path = tmp_path / "letters.db"
    with sqlite3.connect(path) as base:
        base.execute("CREATE TABLE recipes (name TEXT)")
    base.close()
    before = path.read_bytes()
    with pytest.raises(LettersError, match="another program"):
        Letters(path).recall()
    assert path.read_bytes() == before


# --- Found in the second round ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("how", ["a long pause", "another wording", "the memory is locked", "the memory is lost"])
async def test_our_own_answer_is_never_taken_for_one_by_hand(
    client: Client, office: Office, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    letters = office.editor.letters
    letters.now = lambda: datetime(2026, 12, 22, tzinfo=UTC)
    await look(client)
    ask_while_open(office)
    office.desk.answer = Answer.YES
    wish = {"video_id": FILM, "text": "Thank you!", "answers": office.site.first, "reason": "They liked it"}
    if how == "another wording":
        office.site.garble = lambda c: c.update(textDisplay="Tank you!")
    with monkeypatch.context() as patch:
        if how == "the memory is locked":
            patch.setattr(Letters, "_connected", lambda _: (_ for _ in ()).throw(sqlite3.OperationalError("locked")))
        result = await client.call_tool("comment_write", wish)
    assert result.is_error is (how == "another wording") and len(office.site.writes) == 1
    if how == "a long pause":
        letters.now = lambda: datetime(2027, 1, 25, tzinfo=UTC)
    elif how == "the memory is lost":
        letters.forget()
    assert waiting(await look(client)) == ["Is it free?"]
    assert waiting(await look(client)) == ["Is it free?"]


async def test_with_a_broken_log_comments_can_still_be_read(client: Client, office: Office) -> None:
    await answer(client, office, Answer.YES, office.site.first)
    office.ledger.path.write_text("{}\n", encoding="utf-8")
    assert await ids(client) == []


@pytest.mark.parametrize("days", [10, 21])
async def test_many_finished_long_threads_stay_finished(
    client: Client, office: Office, monkeypatch: pytest.MonkeyPatch, days: int
) -> None:
    monkeypatch.setattr("night_editor.inbox.FETCHED_MOST", 3)
    for i in range(4, 8):
        many_answers(office, office.site.somebody_writes(f"Thread {i}"))
    for _ in range(4):
        await put_all_away(client)
    for i in range(4):
        many_answers(office, office.site.somebody_writes(f"Thread {i}"))
    for i in range(12):
        moved_on(office, i / 100)
        left = [c["id"] for c in (await look(client))["comments"]]
    assert len(left) == 3, "these stay open and want to be read each time"
    office.site.sent.clear()
    seen: set[str] = set()
    for i in range(1, 8):
        moved_on(office, i * days)
        seen |= set(waiting(await look(client)))
    assert not {f"Thread {i}" for i in range(4, 8)} & seen


async def test_after_a_long_pause_the_mark_stays_until_all_is_read(
    client: Client, office: Office, monkeypatch: pytest.MonkeyPatch
) -> None:
    for i in range(8):
        many_answers(office, office.site.somebody_writes(f"Thread {i}"))
    for _ in range(12):
        await put_all_away(client)
    assert await ids(client) == []
    monkeypatch.setattr("night_editor.inbox.FETCHED_MOST", 3)
    moved_on(office, KEPT.days + 1)
    for _ in range(4):
        assert await ids(client) == []


async def test_an_answer_that_never_arrived_closes_nothing(client: Client, office: Office) -> None:
    question = office.site.somebody_writes("Which headset?", thread=office.site.first)
    await look(client)
    office.site.lists_are_late = office.site.lose_the_answer = True
    office.desk.answer = Answer.YES
    wish = {"video_id": FILM, "text": "A Quest 3", "answers": question, "reason": "They asked"}
    assert (await client.call_tool("comment_write", wish)).is_error
    office.site.lists_are_late = office.site.lose_the_answer = False
    office.site.comments.popitem()  # it was lost for good
    office.site._not_listed.clear()
    await answer(client, office, Answer.YES, office.site.first)
    assert await ids(client) == [], "perhaps it only shows late"
    moved_on(office, 2)
    assert waiting(await look(client)) == ["Which headset?"]


async def test_a_deleted_comment_does_not_stay_in_the_file(client: Client, office: Office) -> None:
    gone = office.site.somebody_writes("Nice", thread=office.site.first)
    await put_all_away(client)
    del office.site.comments[gone]
    for week in range(1, 6):
        moved_on(office, week * 7)
        assert await ids(client) == []
    raw = office.editor.letters.path.read_bytes()
    assert gone.encode() not in raw and office.site.first.encode() in raw


async def test_later_after_an_answer(client: Client, office: Office) -> None:
    await answer(client, office, Answer.YES, office.site.first)
    office.site.comments[next(reversed(office.site.comments))]["publishedAt"] = "2026-12-23T11:00:00Z"
    assert await ids(client) == []
    assert await put_away(client, office.site.first, days=3) == {"put_away": 1}
    assert await ids(client) == []
    moved_on(office, 4)
    assert await ids(client) == [office.site.first]
    assert await ids(client) == [office.site.first], "and not only once"
    office.site.somebody_writes("There is news!", thread=office.site.first, author=MINE)
    office.site.comments[next(reversed(office.site.comments))]["publishedAt"] = "2099-01-01T00:00:00Z"
    assert await ids(client) == []


async def test_a_slow_look_does_not_open_an_answered_comment(client: Client, office: Office) -> None:
    office.site.somebody_writes("Wrong", thread=office.site.first, author=MINE)
    assert await ids(client) == []
    office.site.comments.popitem()
    other = another_inbox(office)
    slow = other.waiting(None)
    right = office.site.somebody_writes("Right", thread=office.site.first, author=MINE)
    office.site.comments[right]["publishedAt"] = "2026-12-23T09:30:00Z"
    assert await ids(client) == []
    assert other.was_shown(slow, {office.site.first}) == ""
    assert await ids(client) == [] == await ids(client)


async def test_a_comment_youtube_had_held_back(client: Client, office: Office) -> None:
    """It is older than the user's answer, and was not there when they wrote it."""
    by_hand = office.site.somebody_writes("Thank you!", thread=office.site.first, author=MINE)
    office.site.comments[by_hand]["publishedAt"] = "2026-12-23T12:00:00Z"
    assert await ids(client) == []
    office.site.somebody_writes("Is it free?", thread=office.site.first)
    assert waiting(await look(client)) == ["Is it free?"]
    assert waiting(await look(client)) == ["Is it free?"]


async def test_what_was_perhaps_answered_and_is_rewritten(client: Client, office: Office) -> None:
    await look(client)
    office.site.lists_are_late = office.site.lose_the_answer = True
    office.desk.answer = Answer.YES
    wish = {"video_id": FILM, "text": "Thank you!", "answers": office.site.first, "reason": "They liked it"}
    assert (await client.call_tool("comment_write", wish)).is_error
    assert await ids(client) == []
    office.site.somebody_rewrites(office.site.first, "Which headset do you use?")
    office.site.comments[office.site.first]["updatedAt"] = "2099-01-01T00:00:00Z"
    assert waiting(await look(client)) == ["Which headset do you use?"]
    office.site.comments.clear()
    moved_on(office, KEPT.days + 1)
    assert await ids(client) == []
    assert office.site.first.encode() not in office.editor.letters.path.read_bytes()


async def test_a_look_at_one_video_says_nothing_about_the_others(client: Client, office: Office) -> None:
    other = office.site.somebody_writes("Hello", video=SECRET)
    assert await ids(client, video_id=FILM) == [office.site.first]
    moved_on(office, KEPT.days + 1)
    assert other in await ids(client)


async def test_the_comment_that_was_answered_is_deleted(client: Client, office: Office) -> None:
    """The answer stands there alone, and is still not one by hand."""
    gone = office.site.somebody_writes("Nice", thread=office.site.first)
    office.site.somebody_writes("Is it free?", thread=office.site.first)
    await answer(client, office, Answer.YES, gone)
    del office.site.comments[gone]
    assert "Is it free?" in waiting(await look(client))
