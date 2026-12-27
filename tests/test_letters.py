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

from night_editor.desk import Answer
from night_editor.inbox import FETCHED_MOST
from night_editor.letters import KEPT, Letters, LettersError
from night_editor.server import build
from night_editor.youtube import DATA
from tests.conftest import Office
from tests.fakes import FILM, MINE, SECRET

pytestmark = pytest.mark.anyio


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


def many_answers(office: Office, thread: str) -> None:
    """More than YouTube sends along with a thread."""
    for i in range(7):
        office.site.somebody_writes(f"Answer {i}", thread=thread)


def moved_on(office: Office, days: float) -> None:
    now = datetime.now(UTC) + timedelta(days=days)
    office.editor.letters._now = lambda: now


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
                for thread in threads:
                    memory.sort(thread, MINE)
                own.keep(memory, {t.id for t in threads}, everywhere=True)
                assert own.put_away([one], "done") == [one]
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
    await look(client)
    await put_away(client, office.site.first)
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
    office.site.comments[office.site.first]["textDisplay"] = "Which headset do you use?"
    (one,) = (await look(client))["comments"]
    assert one["waiting"] == "new"
    assert one["replies"][-1]["text"] == "Thank you all!", "the AI sees that there was an answer"


async def test_a_long_thread_that_is_looked_at_is_not_forgotten(client: Client, office: Office) -> None:
    many_answers(office, office.site.first)
    await look(client)
    await put_away(client, office.site.first)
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
    await look(client)
    await put_away(client, office.site.first, days=3)
    assert await ids(client) == [] == await ids(client)
    moved_on(office, 4)
    assert await ids(client) == [office.site.first]


async def test_a_rewritten_comment_is_a_new_one(client: Client, office: Office) -> None:
    await look(client)
    await put_away(client, office.site.first)
    office.site.comments[office.site.first]["textDisplay"] = "Which headset do you use?"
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
    assert await put_away(client, office.site.first, never) == {"put_away": 1, "never_shown": [never]}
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


async def test_one_answer_for_two_that_were_shown(client: Client, office: Office) -> None:
    office.site.somebody_writes("Great!", thread=office.site.first)
    await look(client)
    await answer(client, office, Answer.YES, office.site.first, "Thank you both!")
    assert await ids(client) == []


async def test_a_flood_in_one_thread_comes_piece_by_piece(client: Client, office: Office) -> None:
    for i in range(25):
        office.site.somebody_writes(f"Spam {i}", thread=office.site.first)
    seen: list[str] = []
    for _ in range(3):
        (one,) = (await look(client))["comments"]
        assert len(one["replies"]) <= 10
        seen += [r["text"] for r in one["replies"] if "waiting" in r]
        await put_away(client, office.site.first)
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
    assert (await look(client))["not_looked_at_yet"] == 5
    assert "not_looked_at_yet" not in await look(client)


async def test_only_one_video(client: Client, office: Office) -> None:
    other = office.site.somebody_writes("Hello", video=SECRET)
    assert await ids(client, video_id=FILM) == [office.site.first]
    assert await ids(client) == [other, office.site.first]


async def test_the_channels_own_comment_waits_for_nobody(client: Client, office: Office) -> None:
    await put_away_all(client)
    office.site.somebody_writes("Which headset do you use?", author=MINE)
    got = await look(client)
    assert (got["comments"], got["dealt_with"]) == ([], {"done": 1})


async def put_away_all(client: Client) -> None:
    await put_away(client, *await ids(client))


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
