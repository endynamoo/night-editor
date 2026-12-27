"""YouTube's Data and Analytics APIs, as much of them as this program needs.

Every request goes through `YouTube._call`, which knows a short list of what may be asked. Deleting is not on it.
"""

from __future__ import annotations

import re
import secrets
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Any, Final, Protocol, Self

from night_editor.comment import Comment, thread_of
from night_editor.errors import NightEditorError
from night_editor.film import Film

DATA: Final = "https://youtube.googleapis.com/youtube/v3/"
UPLOAD: Final = "https://youtube.googleapis.com/upload/youtube/v3/"
ANALYTICS: Final = "https://youtubeanalytics.googleapis.com/v2/"

_READS: Final = frozenset({DATA + "channels", DATA + "videos", DATA + "playlistItems", ANALYTICS + "reports"})
# YouTube wants the permission to change things for these, even though they only read.
_READS_WITH_WRITE: Final = frozenset({DATA + "commentThreads", DATA + "comments"})
_WRITES: Final = frozenset(
    {
        ("PUT", DATA + "videos"),
        ("POST", UPLOAD + "thumbnails/set"),
        ("POST", UPLOAD + "videos"),
        ("POST", DATA + "commentThreads"),
        ("POST", DATA + "comments"),
    }
)

_COMMENTS_NEED_MORE: Final = (
    "YouTube shows comments only to programs that may also change the channel. If the user wants that, they can allow "
    "it in a terminal: night-editor login --write. Night Editor still asks before every change"
)

TITLE_MOST: Final = 100
DESCRIPTION_MOST: Final = 5000
TAGS_MOST: Final = 500
CATEGORIES: Final = {
    "1": "Film & Animation",
    "2": "Autos & Vehicles",
    "10": "Music",
    "15": "Pets & Animals",
    "17": "Sports",
    "19": "Travel & Events",
    "20": "Gaming",
    "22": "People & Blogs",
    "23": "Comedy",
    "24": "Entertainment",
    "25": "News & Politics",
    "26": "Howto & Style",
    "27": "Education",
    "28": "Science & Technology",
    "29": "Nonprofits & Activism",
}
SHORT_MOST: Final = 180  # seconds
PAGES_MOST: Final = 10  # of one list, a hundred on each


_THREADS: Final = {"textFormat": "plainText"}


def _thread(item: Mapping[str, Any]) -> Comment:
    """The first comment, with as many answers as YouTube has sent along."""
    thread = item["snippet"]
    return replace(
        Comment.from_item(thread["topLevelComment"]),
        video_id=str(thread.get("videoId", "")),
        many_replies=int(thread.get("totalReplyCount", 0)),
        replies=tuple(Comment.from_item(c) for c in item.get("replies", {}).get("comments", ())),
    )


class YouTubeError(NightEditorError):
    """YouTube said no, or could not be reached. The text is fit for the model: no address, no token."""


class NoAnswer(YouTubeError):
    """None came, or YouTube itself had trouble: nobody knows what became of the request."""


class ChangedMeanwhile(YouTubeError):
    """The video is no longer as it was when the proof was made."""


@dataclass(frozen=True, slots=True)
class Reply:
    status: int
    body: Mapping[str, Any]


class Transport(Protocol):
    """Sends one request with one of the user's two permissions. A `body` of bytes is a file, any other is JSON."""

    def send(
        self,
        method: str,
        url: str,
        params: Mapping[str, str],
        body: Mapping[str, Any] | bytes | None,
        headers: Mapping[str, str],
    ) -> Reply: ...

    def upload(
        self, url: str, params: Mapping[str, str], body: Mapping[str, Any], film: Film, check: Callable[[], None]
    ) -> Reply:
        """Sends a whole file, and its last piece only if it is still the one that was looked at. `NoAnswer` only if
        that last piece may have arrived: without it there is no video."""


_CONTROL: Final = {"Cc", "Zl", "Zp", "Cs"}


def tags_length(tags: tuple[str, ...]) -> int:
    """As YouTube counts: a separator between two, and two quotation marks round a tag with a space."""
    return sum(len(t) + (2 if " " in t else 0) for t in tags) + max(0, len(tags) - 1)


# What an update of `snippet` writes. YouTube clears what is left out, so all of it is sent back each time.
_KEPT: Final = ("categoryId", "defaultLanguage", "defaultAudioLanguage")
# The same for an update of `status`: left out, these fall back to what YouTube likes best.
_SETTINGS: Final = ("license", "embeddable", "publicStatsViewable")


@dataclass(frozen=True, slots=True)
class VideoText:
    """The words of a video, and what has to go along with them."""

    title: str
    description: str
    tags: tuple[str, ...]
    kept: Mapping[str, str] = field(default_factory=dict)

    @classmethod
    def from_snippet(cls, s: Mapping[str, Any]) -> Self:
        return cls(
            title=str(s.get("title", "")),
            description=str(s.get("description", "")),
            tags=tuple(str(t) for t in s.get("tags", ())),
            kept={k: str(s[k]) for k in _KEPT if s.get(k)},
        )

    def to_snippet(self) -> dict[str, Any]:
        return {"title": self.title, "description": self.description, "tags": list(self.tags), **self.kept}

    @property
    def words(self) -> tuple[str, str, tuple[str, ...]]:
        return self.title, self.description, self.tags

    def reads_as(self, other: VideoText) -> bool:
        """YouTube keeps the tags in an order of its own."""
        return replace(self, tags=tuple(sorted(self.tags))) == replace(other, tags=tuple(sorted(other.tags)))

    @property
    def spoken(self) -> str:
        return self.kept.get("defaultAudioLanguage", "")

    def with_a_spoken_language(self) -> VideoText:
        """A video without one is given "en-US" by YouTube on every update, whatever is spoken in it. So we name one
        ourselves, the language of the title, and it can be shown before it happens."""
        if self.spoken:
            return self
        return replace(self, kept={**self.kept, "defaultAudioLanguage": self.kept.get("defaultLanguage", "en-US")})

    def with_words_of(self, other: VideoText) -> VideoText:
        return replace(self, title=other.title, description=other.description, tags=other.tags)

    def problems(self) -> list[str]:
        """What YouTube would refuse, or drop without a word."""
        said = []
        if not self.title.strip():
            said.append("the title is empty")
        if len(self.title) > TITLE_MOST:
            said.append(f"the title has {len(self.title)} characters, {TITLE_MOST} are allowed")
        if len(self.description) > DESCRIPTION_MOST:
            said.append(f"the description has {len(self.description)} characters, {DESCRIPTION_MOST} are allowed")
        if (n := tags_length(self.tags)) > TAGS_MOST:
            said.append(f"the tags have {n} characters together, {TAGS_MOST} are allowed")
        if any(c in self.title + self.description for c in "<>"):
            said.append("the title and the description may not contain < or >")
        if any(unicodedata.category(c) in _CONTROL for c in self.title + "".join(self.tags)):
            said.append("the title and the tags are one line each, without control characters")
        if any(unicodedata.category(c) in _CONTROL for c in self.description if c not in "\n\t"):
            said.append("the description has control characters in it")
        if len(set(self.tags)) != len(self.tags) or any(not t.strip() or "," in t for t in self.tags):
            said.append("each tag once, none empty, none with a comma")
        return said


@dataclass(frozen=True, slots=True)
class Video:
    id: str
    etag: str
    channel_id: str
    published_at: str
    privacy: str
    text: VideoText
    views: int
    likes: int
    comments: int
    processed: bool = True
    own_picture: bool = False
    short: bool = False
    pictures: tuple[str, ...] = ()  # where its picture can be seen, the best first
    goes_public: str = ""  # when, if that is planned
    settings: Mapping[str, Any] = field(default_factory=dict)

    @property
    def url(self) -> str:
        return f"https://www.youtube.com/watch?v={self.id}"

    @classmethod
    def from_item(cls, item: Mapping[str, Any]) -> Self:
        s, n = item["snippet"], item.get("statistics", {})
        return cls(
            id=item["id"],
            etag=item.get("etag", ""),
            channel_id=s.get("channelId", ""),
            published_at=s.get("publishedAt", ""),
            privacy=item.get("status", {}).get("privacyStatus", ""),
            text=VideoText.from_snippet(s),
            views=int(n.get("viewCount", 0)),
            likes=int(n.get("likeCount", 0)),
            comments=int(n.get("commentCount", 0)),
            processed=item.get("status", {}).get("uploadStatus", "processed") == "processed",
            own_picture=bool(item.get("contentDetails", {}).get("hasCustomThumbnail")),
            short=_is_short(item),
            pictures=_pictures(s.get("thumbnails", {})),
            goes_public=item.get("status", {}).get("publishAt", ""),
            settings={k: v for k, v in item.get("status", {}).items() if k in _SETTINGS},
        )


def _is_short(item: Mapping[str, Any]) -> bool:
    """YouTube does not say it in one word: upright or square, and three minutes at the most."""
    player = item.get("player", {})
    wide, high = int(player.get("embedWidth", 0)), int(player.get("embedHeight", 0))
    long = re.fullmatch(r"PT(?:(\d+)M)?(?:(\d+)S)?", item.get("contentDetails", {}).get("duration", ""))
    return long is not None and 0 < wide <= high and int(long[1] or 0) * 60 + int(long[2] or 0) <= SHORT_MOST


def _pictures(sizes: Mapping[str, Mapping[str, Any]]) -> tuple[str, ...]:
    """The upright one of a Short first, then the largest."""

    def rank(name: str) -> tuple[bool, int]:
        return name == "shortsAspectRatio", int(sizes[name].get("width", 0)) * int(sizes[name].get("height", 0))

    return tuple(sizes[name]["url"] for name in sorted(sizes, key=rank, reverse=True))


@dataclass(frozen=True, slots=True)
class Channel:
    id: str
    title: str
    uploads: str
    subscribers: int
    views: int
    videos: int


class YouTube:
    """The user's own channel. `write` is there only once the user has allowed it."""

    def __init__(
        self, read: Transport, write: Transport | None = None, look: Callable[[str], bytes | None] = lambda _: None
    ) -> None:
        self._read = read
        self._write = write
        self._look = look  # fetches a picture everybody may see, without any permission
        self._mine: Channel | None = None

    @property
    def can_write(self) -> bool:
        return self._write is not None

    def _call(
        self,
        method: str,
        url: str,
        params: Mapping[str, str],
        body: Mapping[str, Any] | bytes | None = None,
        headers: Mapping[str, str] | None = None,
        *,
        as_writer: bool = False,
    ) -> Mapping[str, Any]:
        line = self._line_for(method, url, as_writer=as_writer)
        return self._judged(line.send(method, url, params, body, headers or {}))

    def _line_for(self, method: str, url: str, *, as_writer: bool = False) -> Transport:
        """The permission a request may use, if it is one that may be made at all."""
        if method == "GET" and url in _READS:
            return self._write if as_writer and self._write else self._read
        if method == "GET" and url in _READS_WITH_WRITE:
            if self._write is None:
                raise YouTubeError(_COMMENTS_NEED_MORE)
            return self._write
        if (method, url) in _WRITES:
            if self._write is None:
                raise YouTubeError("this computer may only read the channel")
            return self._write
        raise YouTubeError(f"{method} of this kind is not something Night Editor does")

    @staticmethod
    def _judged(reply: Reply) -> Mapping[str, Any]:
        if reply.status == 412:  # noqa: PLR2004  (If-Match: somebody else was faster)
            raise ChangedMeanwhile("the video was changed by somebody else in the meantime; nothing was written")
        if not 200 <= reply.status < 300:  # noqa: PLR2004
            error = reply.body.get("error", {})
            why = error.get("message", "") if isinstance(error, Mapping) else ""
            kind = NoAnswer if reply.status >= 500 else YouTubeError  # noqa: PLR2004
            raise kind(f"YouTube answered {reply.status}{': ' + str(why)[:300] if why else ''}")
        return reply.body

    # --- Reading ---------------------------------------------------------------------------------------------------

    def channel(self) -> Channel:
        self._mine = self._channel(as_writer=False)
        return self._mine

    def writer(self) -> Channel:
        """The channel in whose name a change goes out. The two permissions are two sign-ins, and somebody with two
        channels can choose another one each time."""
        return self._channel(as_writer=True)

    def _channel(self, *, as_writer: bool) -> Channel:
        params = {"part": "snippet,statistics,contentDetails", "mine": "true"}
        items = self._call("GET", DATA + "channels", params, as_writer=as_writer).get("items", [])
        if not items:
            raise YouTubeError("this account has no channel")
        c = items[0]
        n = c.get("statistics", {})
        return Channel(
            id=c["id"],
            title=c["snippet"]["title"],
            uploads=c["contentDetails"]["relatedPlaylists"]["uploads"],
            subscribers=int(n.get("subscriberCount", 0)),
            views=int(n.get("viewCount", 0)),
            videos=int(n.get("videoCount", 0)),
        )

    @property
    def own(self) -> Channel:
        """The channel, asked for once: its name and id do not change while this runs."""
        return self._mine or self.channel()

    def videos(self, many: int) -> list[Video]:
        """The newest uploads, the private ones too."""
        page = self._call(
            "GET",
            DATA + "playlistItems",
            {"part": "contentDetails", "playlistId": self.own.uploads, "maxResults": str(many)},
        )
        ids = [i["contentDetails"]["videoId"] for i in page.get("items", [])]
        return self._videos(ids) if ids else []

    def _videos(self, ids: list[str]) -> list[Video]:
        got = self._call(
            "GET",
            DATA + "videos",
            {"part": "snippet,status,statistics,contentDetails,player", "id": ",".join(ids), "maxHeight": "720"},
        )
        by_id = {i["id"]: Video.from_item(i) for i in got.get("items", [])}
        return [by_id[i] for i in ids if i in by_id]

    def video(self, video_id: str) -> Video:
        """One of the user's own videos."""
        return self.some([video_id])[0]

    def some(self, ids: list[str]) -> list[Video]:
        """Several of them, or none if one is not the user's."""
        found = self._videos(ids)
        if len(found) != len(ids) or any(v.channel_id != self.own.id for v in found):
            raise YouTubeError("there is no such video on this channel")
        return found

    def picture(self, video: Video) -> bytes:
        """The picture a video has now. YouTube names some sizes that are not there, so the first that is.

        For two hours after a change the plain address still gives the old one. One nobody has asked for yet does not.
        """
        for url in video.pictures:
            if data := self._look(url if "?" in url else f"{url}?fresh={secrets.token_hex(8)}"):
                return data
        raise YouTubeError("the picture the video has now could not be read")

    def comments(self, video_id: str | None, many: int, *, replies: bool = True) -> list[Comment]:
        """The newest threads under one of the user's videos, or under all of them, with every answer in them."""
        return self._threads({**self._under(video_id), "maxResults": str(many), "order": "time"}, replies=replies)

    def _under(self, video_id: str | None) -> dict[str, str]:
        return {"videoId": self.video(video_id).id} if video_id else {"allThreadsRelatedToChannelId": self.own.id}

    def all_threads(self, video_id: str | None) -> tuple[list[Comment], bool]:
        """The newest thousand, and whether there are more. YouTube sends at most five answers along with each:
        `many_replies` says how many there are, and `with_all_answers` fetches them."""
        found: dict[str, Comment] = {}  # one that is written meanwhile moves the others to the next page
        asked = {**_THREADS, "part": "snippet,replies", "maxResults": "100", "order": "time", **self._under(video_id)}
        for _ in range(PAGES_MOST):
            page = self._call("GET", DATA + "commentThreads", asked)
            found |= {t.id: t for t in map(_thread, page.get("items", []))}
            if not (more := page.get("nextPageToken")):
                return list(found.values()), False
            asked["pageToken"] = str(more)
        return list(found.values()), True

    def with_all_answers(self, thread: Comment) -> Comment:
        return replace(thread, replies=tuple(self._comments({"parentId": thread.id, "maxResults": "100"})))

    def thread(self, comment_id: str) -> Comment:
        """The first comment of the thread this one is in, with all answers."""
        if not (found := self._threads({"id": thread_of(comment_id)}, replies=True)):
            raise YouTubeError("there is no such comment, or not any more")
        return found[0]

    def comment(self, comment_id: str) -> Comment:
        found = self._comments({"id": comment_id})
        if not found:
            raise YouTubeError("there is no such comment, or not any more")
        return found[0]

    def _threads(self, which: Mapping[str, str], *, replies: bool) -> list[Comment]:
        parts = "snippet,replies" if replies else "snippet"
        page = self._call("GET", DATA + "commentThreads", {**_THREADS, "part": parts, **which})
        found = map(_thread, page.get("items", []))
        return [self.with_all_answers(t) if replies and t.many_replies > len(t.replies) else t for t in found]

    def _comments(self, which: Mapping[str, str]) -> list[Comment]:
        found, asked = [], {"part": "snippet", "textFormat": "plainText", **which}
        for _ in range(PAGES_MOST):
            page = self._call("GET", DATA + "comments", asked)
            found += [Comment.from_item(c) for c in page.get("items", [])]
            if not (more := page.get("nextPageToken")):
                break
            asked["pageToken"] = str(more)
        return found

    def daily(self, days: int, video_id: str | None, today: date) -> list[dict[str, Any]]:
        """Views, minutes watched and new subscribers for each day. YouTube is two or three days behind."""
        params = {
            "ids": "channel==MINE",
            "startDate": (today - timedelta(days=days)).isoformat(),
            "endDate": today.isoformat(),
            "metrics": "views,estimatedMinutesWatched,averageViewDuration,subscribersGained",
            "dimensions": "day",
            "sort": "day",
        }
        if video_id:
            params["filters"] = f"video=={self.video(video_id).id}"
        report = self._call("GET", ANALYTICS + "reports", params)
        names = [h["name"] for h in report.get("columnHeaders", [])]
        return [dict(zip(names, row, strict=True)) for row in report.get("rows", [])]

    # --- Writing ---------------------------------------------------------------------------------------------------

    def write_text(self, video: Video, text: VideoText) -> str:
        """Replaces the words of `video`, if it is still the one that was read."""
        headers = {"If-Match": video.etag} if video.etag else {}
        self._call("PUT", DATA + "videos", {"part": "snippet"}, {"id": video.id, "snippet": text.to_snippet()}, headers)
        return video.id

    def write_visibility(self, video: Video, privacy: str, at: str) -> str:
        """Who may see it. With `at` it stays private until then and is public from then on."""
        status = {**video.settings, "privacyStatus": privacy} | ({"publishAt": at} if at else {})
        headers = {"If-Match": video.etag} if video.etag else {}
        self._call("PUT", DATA + "videos", {"part": "status"}, {"id": video.id, "status": status}, headers)
        return video.id

    def write_picture(self, video: Video, jpeg: bytes) -> str:
        params = {"videoId": video.id, "uploadType": "media"}
        self._call("POST", UPLOAD + "thumbnails/set", params, jpeg, {"Content-Type": "image/jpeg"})
        return video.id

    def write_comment(self, video: Video, text: str, thread: str) -> str:
        """A new comment under the user's own video, or in a thread there an answer. Gives back its id."""
        words = {"textOriginal": text}
        if thread:
            made = self._call(
                "POST", DATA + "comments", {"part": "snippet"}, {"snippet": {"parentId": thread, **words}}
            )
        else:
            body = {"snippet": {"videoId": video.id, "topLevelComment": {"snippet": words}}}
            made = self._call("POST", DATA + "commentThreads", {"part": "snippet"}, body)
        if not (comment_id := str(made.get("id", ""))):
            raise NoAnswer("YouTube took the comment and did not name it")
        return comment_id

    def upload(self, film: Film, text: VideoText, *, for_kids: bool, check: Callable[[], None]) -> str:
        """A new video, private in any case, and its id."""
        url = UPLOAD + "videos"
        body = {
            "snippet": text.to_snippet(),
            "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": for_kids},
        }
        params = {"uploadType": "resumable", "part": "snippet,status"}
        made = self._judged(self._line_for("POST", url).upload(url, params, body, film, check))
        if not (video_id := str(made.get("id", ""))):
            raise NoAnswer("YouTube took the file and did not name the video")
        return video_id
