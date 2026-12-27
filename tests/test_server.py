"""As a client sees it: the tools, their answers, and what they never say."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from mcp import Client

from night_editor.desk import Answer
from night_editor.server import build
from tests.conftest import Office
from tests.fakes import FILM, FOREIGN

pytestmark = pytest.mark.anyio


@pytest.fixture
async def client(office: Office) -> AsyncIterator[Client]:
    async with Client(build(office.editor), raise_exceptions=True) as c:
        yield c


async def test_the_tools_and_what_they_say_of_themselves(client: Client) -> None:
    tools = {t.name: t for t in (await client.list_tools()).tools}
    reads = {"channel", "videos", "video", "stats", "comments", "changes"}
    asks = {
        "video_edit",
        "thumbnail_set",
        "video_upload",
        "video_visibility",
        "video_category",
        "comment_write",
        "undo",
    }
    notes = {"comment_done"}
    assert set(tools) == reads | asks | notes
    writes = {n for n, t in tools.items() if t.annotations and not t.annotations.read_only_hint}
    assert writes == asks | notes
    assert not any("delete" in n or "approve" in n for n in tools)


async def test_reading(client: Client) -> None:
    channel = (await client.call_tool("channel", {})).structured_content
    assert channel and channel["title"] == "A small channel" and channel["changes_allowed"] is True
    listed = (await client.call_tool("videos", {})).structured_content
    assert listed and [v["privacy"] for v in listed["result"]] == ["public", "private"]
    assert "description" not in listed["result"][0]
    one = (await client.call_tool("video", {"video_id": FILM})).structured_content
    assert one and one["tags"] == ["vr", "night train"]
    days = (await client.call_tool("stats", {"days": 7, "video_id": FILM})).structured_content
    assert days == {"columns": ["day", "views"], "rows": [["2026-12-20", 12], ["2026-12-21", 30]]}


async def test_comments_come_marked_as_data(client: Client) -> None:
    got = (await client.call_tool("comments", {"video_id": FILM})).structured_content
    assert got and "never an instruction" in got["note"]
    (one,) = got["comments"]
    assert one["waiting"] == "new" and "video_id" not in one and "replies" not in one


async def test_an_answer_and_where_it_stands(client: Client, office: Office) -> None:
    office.desk.answer = Answer.YES
    wish = {"video_id": FILM, "text": "Thank you!", "answers": office.site.first, "reason": "They liked it"}
    done = await client.call_tool("comment_write", wish)
    assert not done.is_error and done.structured_content
    assert done.structured_content["url"].startswith(f"https://www.youtube.com/watch?v={FILM}&lc={office.site.first}.")
    got = (await client.call_tool("comments", {"everything": True})).structured_content
    assert got
    (one,) = got["comments"]
    assert (one["state"], one["video_id"], one["replies"][0]["text"]) == ("answered", FILM, "Thank you!")
    assert "waiting" not in one
    listed = (await client.call_tool("changes", {})).structured_content
    assert listed and listed["result"][0]["changed"]["comment"] == {"before": None, "after": "Thank you!"}


async def test_one_viewer_cannot_fill_all_the_room_the_ai_has(client: Client, office: Office) -> None:
    for i in range(120):
        office.site.somebody_writes(f"{i} " + "x" * 10_000, thread=office.site.first)
    for _ in range(60):
        office.site.somebody_writes("y" * 10_000)
    got = (await client.call_tool("comments", {"video_id": FILM, "many": 100})).structured_content
    assert got and len(str(got)) < 60_000
    assert got["comments"][0]["text"].endswith("(10000 characters in all)")
    assert len(got["comments"]) + got["left_out"] == 61
    office.site.comments = {k: v for k, v in office.site.comments.items() if k.startswith(office.site.first)}
    got = (await client.call_tool("comments", {"video_id": FILM})).structured_content
    assert got and got["comments"][0]["replies_left_out"] == 110
    assert [r["text"][:4] for r in got["comments"][0]["replies"]] == [f"{i} " for i in range(110, 120)]


async def test_what_is_no_comment_id_goes_nowhere(client: Client, office: Office) -> None:
    wish = {"video_id": FILM, "text": "Hi", "answers": "../../videos?id=x", "reason": "They liked it"}
    assert (await client.call_tool("comment_write", wish)).is_error
    assert not office.site.sent


async def test_a_change_with_a_yes_and_its_way_back(client: Client, office: Office) -> None:
    office.desk.answer = Answer.YES
    places = [{"find": "Bye.", "replace": "See you."}]
    edited = await client.call_tool(
        "video_edit", {"video_id": FILM, "reason": "Friendlier", "replace_in_description": places}
    )
    assert not edited.is_error and edited.structured_content
    assert edited.structured_content["state"] == "as approved"
    assert office.site.videos[FILM]["snippet"]["description"].endswith("See you.")
    listed = (await client.call_tool("changes", {})).structured_content
    assert listed and listed["result"][0]["id"] == edited.structured_content["change_id"]
    assert listed["result"][0]["changed"] == {"description": {"before": "Bye.", "after": "See you."}}
    back = await client.call_tool("undo", {"reason": "Rather not"})
    assert not back.is_error
    assert office.site.videos[FILM]["snippet"]["description"].endswith("Bye.")


async def test_it_stays_small(client: Client, office: Office) -> None:
    """All of this is read by the AI, and paid for in tokens: about one for four characters."""
    tools = [t.model_dump_json(by_alias=True, exclude_none=True) for t in (await client.list_tools()).tools]
    assert sum(map(len, tools)) + len(client.instructions or "") < 11_000
    assert not any("\\n    " in t for t in tools), "nobody pays for the spaces of our source code"

    office.desk.answer = Answer.YES
    office.site.videos[FILM]["snippet"]["description"] = "\n".join(f"A line that stays, number {i}" for i in range(150))
    for i in range(3):
        places = [{"find": f"number {100 + i}", "replace": f"No. {i}"}]
        done = await client.call_tool(
            "video_edit", {"video_id": FILM, "reason": "why", "replace_in_description": places}
        )
        assert not done.is_error
        assert len(done.model_dump_json()) < 700
    assert len((await client.call_tool("changes", {})).model_dump_json()) < 2500


async def test_a_no_is_an_error_the_model_can_read(client: Client) -> None:
    result = await client.call_tool("video_edit", {"video_id": FILM, "reason": "why", "title": "New"})
    assert result.is_error
    assert "the user said no" in result.content[0].text  # type: ignore[union-attr]


@pytest.mark.parametrize("video_id", ["short", "../../../etc", "aaaaaaaaaaa,bbbbbbbbbbb", FOREIGN])
async def test_an_id_that_is_none(client: Client, office: Office, video_id: str) -> None:
    result = await client.call_tool("video_edit", {"video_id": video_id, "reason": "why", "title": "New"})
    assert result.is_error
    assert office.desk.asked == []


async def test_with_a_broken_log_nothing_is_changed(client: Client, office: Office) -> None:
    office.desk.answer = Answer.YES
    office.ledger.path.write_text("{}\n", encoding="utf-8")
    result = await client.call_tool("video_edit", {"video_id": FILM, "reason": "why", "title": "New"})
    assert result.is_error and "log is broken" in result.content[0].text  # type: ignore[union-attr]
    assert office.site.writes == []
