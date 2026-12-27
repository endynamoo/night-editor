"""A comment under a video, and what YouTube takes for one."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final, Self

COMMENT_MOST: Final = 10_000
NAME_MOST: Final = 80
_CONTROL: Final = {"Cc", "Zl", "Zp", "Cs"}
# YouTube puts one in front of the name in many an answer. An alarm at each of these would soon be overlooked.
_BEFORE_A_NAME: Final = re.compile("\u200b(?=@)")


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
    liked: bool = False  # by the channel itself. Its heart a program cannot see
    edited: str = ""  # when it was last written; without a change that is `at`
    video_id: str = ""
    many_replies: int = 0  # YouTube sends a few of them along, not always all
    replies: tuple[Comment, ...] = ()

    @classmethod
    def from_item(cls, item: Mapping[str, Any]) -> Self:
        s = item["snippet"]
        text = str(s.get("textOriginal") or s.get("textDisplay", ""))
        return cls(
            id=str(item.get("id", "")),
            author=_one_line(str(s.get("authorDisplayName", ""))),
            author_id=str(s.get("authorChannelId", {}).get("value", "")),
            at=str(s.get("publishedAt", "")),
            likes=int(s.get("likeCount", 0)),
            text=text.removeprefix("\u200b") if text.startswith("\u200b@") else text,
            picture=bool(s.get("imageUrl")),
            liked=s.get("viewerRating") == "like",
            edited=str(s.get("updatedAt") or s.get("publishedAt", "")),
        )

    @property
    def words(self) -> str:
        """For somebody who is to answer it."""
        return "\n".join(filter(None, (self.text, "(a picture; it is on YouTube)" if self.picture else "")))

    @property
    def thread(self) -> tuple[Comment, ...]:
        """The first one and the answers, as they were written."""
        return (self, *sorted(self.replies, key=lambda c: c.at))


def _one_line(name: str) -> str:
    """A name with line breaks in it could look like more than a name."""
    name = " ".join(name.split())
    return name if len(name) <= NAME_MOST else f"{name[:NAME_MOST]}\u2026"


def bare(text: str) -> str:
    """To tell whether two comments say the same: without what YouTube may change, or a space more or less."""
    return " ".join(_BEFORE_A_NAME.sub("", unicodedata.normalize("NFC", text)).split())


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
