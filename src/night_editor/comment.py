"""A comment under a video, and what YouTube takes for one."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final, Self

COMMENT_MOST: Final = 10_000
_CONTROL: Final = {"Cc", "Zl", "Zp", "Cs"}
# YouTube puts one in front of the name in many an answer. An alarm at each of these would soon be overlooked.
_BEFORE_A_NAME: Final = re.compile("^\u200b(?=@)")


@dataclass(frozen=True, slots=True)
class Comment:
    """One comment. The first one of a thread has the answers to it."""

    id: str
    author: str
    author_id: str
    at: str
    likes: int
    text: str
    picture: bool = False  # a GIF or an image, often without a word
    video_id: str = ""
    many_replies: int = 0  # YouTube sends a few of them along, not always all
    replies: tuple[Comment, ...] = ()

    @classmethod
    def from_item(cls, item: Mapping[str, Any]) -> Self:
        s = item["snippet"]
        return cls(
            id=str(item.get("id", "")),
            author=str(s.get("authorDisplayName", "")),
            author_id=str(s.get("authorChannelId", {}).get("value", "")),
            at=str(s.get("publishedAt", "")),
            likes=int(s.get("likeCount", 0)),
            text=_BEFORE_A_NAME.sub("", str(s.get("textOriginal") or s.get("textDisplay", ""))),
            picture=bool(s.get("imageUrl")),
        )

    @property
    def words(self) -> str:
        """For somebody who is to answer it."""
        return "\n".join(filter(None, (self.text, "(a picture; it is on YouTube)" if self.picture else "")))

    @property
    def thread(self) -> tuple[Comment, ...]:
        """The first one and the answers, as they were written."""
        return (self, *sorted(self.replies, key=lambda c: c.at))


def thread_of(comment_id: str) -> str:
    """An answer's id is that of the first comment, a dot, and its own."""
    return comment_id.partition(".")[0]


def problems(text: str) -> list[str]:
    said = []
    if not text:
        said.append("the comment is empty")
    if len(text) > COMMENT_MOST:
        said.append(f"the comment has {len(text)} characters, {COMMENT_MOST} are allowed")
    if any(unicodedata.category(c) in _CONTROL for c in text if c != "\n"):
        said.append("the comment has control characters in it")
    return said
