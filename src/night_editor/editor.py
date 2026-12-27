"""The one way a change can take: read, show, ask, look again, keep the old, write, read back."""

from __future__ import annotations

import base64
import difflib
import hashlib
import json
import re
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from itertools import islice
from typing import Any, Literal

from filelock import FileLock, Timeout

from night_editor.archive import Archive, Cutting
from night_editor.comment import Comment, bare, problems, thread_of
from night_editor.desk import Answer, Desk
from night_editor.errors import NightEditorError
from night_editor.files import FileError
from night_editor.film import Film, look_at
from night_editor.ledger import Ledger, LedgerBroken
from night_editor.letters import Letters, LettersError, Sent, as_written, seal
from night_editor.picture import PictureError, Shot, drawn_anew, read, unfolded
from night_editor.proof import Change, Moving, NewVideo, Picture, Proof
from night_editor.text import hidden_characters
from night_editor.youtube import (
    CATEGORIES,
    DESCRIPTION_MOST,
    Channel,
    NoAnswer,
    Video,
    VideoText,
    YouTube,
    YouTubeError,
)

REASON_MOST = 300
READ_BACK_TRIES = 4
READ_BACK_TRIES_UPLOAD, UPLOAD_PAUSE = 15, 5  # the tags of a new video come half a minute after the rest
MANY = 10_000
ALIKE = 0.8  # with less in common, a line is not one that was meant
SWAPS_MOST = 50
VIDEOS_MOST = 50  # in one question; YouTube gives as many at once
SOON = timedelta(minutes=5)
WAIT_FOR_A_TURN = 600  # seconds, while another question is open
WAITING_MOST = 8  # so many calls at once; more would leave no thread for reading
ASKS_FOR_A_CHANGE = 2  # so many questions for each change a day allows: nobody is asked until they are tired

_READ_ONLY = (
    "this computer may only read the channel. The user can allow changes in a terminal: night-editor login --write"
)


class Refused(NightEditorError):
    """The change was not made, or not for sure. The text tells the model why, and what to do next."""


class NeedsNoAnswer(Refused):
    """The user has seen the comment, and it is dealt with."""


@dataclass(frozen=True, slots=True)
class Swap:
    """One place in a long description: this text, once in there, becomes that."""

    find: str
    replace: str


@dataclass(frozen=True, slots=True)
class Done:
    change_id: str
    video: Video
    state: Literal["as approved", "sent as approved"] = "as approved"
    comment: str = ""  # its id, if it is one that was written


@dataclass(frozen=True, slots=True)
class _Plan:
    """A change that is ready to be asked about, whatever it changes."""

    tool: str
    video: Video | None  # None: there is none yet
    proof: Proof
    wish: str
    before: dict[str, Any]
    after: dict[str, Any]
    is_still: Callable[[], bool]  # what was shown as "before" is what is there
    write: Callable[[], str]  # gives back the video's id
    is_done: Callable[[Video], bool]
    old_picture: bytes | None = None
    was_left: Callable[[], bool] = lambda: False  # somebody stopped waiting before anything could be there
    new: Literal["", "video", "comment"] = ""  # what was not there before, so that there is no way back to it
    made: dict[str, str] = field(default_factory=dict)  # what is known only after writing, for the log
    answers: str = ""  # the comment this is an answer to, in its wording of now

    @property
    def way_out(self) -> str:
        return "say that they can delete it on YouTube themselves" if self.new else "offer to undo it"


def _closest(line: str, text: str) -> str:
    """For somebody who mistyped a line: the one with the most letters in common. Finding the truly closest would take
    minutes with a text made for it."""
    alike = {x: difflib.SequenceMatcher(None, line, x, autojunk=False).quick_ratio() for x in set(text.split("\n"))}
    best = max(alike, key=lambda x: alike[x])
    return best if alike[best] >= ALIKE else ""


def swapped(text: str, swaps: tuple[Swap, ...]) -> str:
    for swap in swaps:
        if (n := text.count(swap.find)) != 1:
            close = "" if n else _closest(swap.find, text)
            hint = f"; the closest line is {close!r}" if close else ""
            raise Refused(f"{swap.find[:80]!r} is in the description {n} times, it has to be there once{hint}")
        text = text.replace(swap.find, swap.replace)
        if len(text) > 2 * DESCRIPTION_MOST:
            raise Refused("the description would be far too long")
    return text


def _fit(swaps: tuple[Swap, ...]) -> None:
    """Looked at before a turn is taken: while one session works on endless texts, all others wait."""
    if len(swaps) > SWAPS_MOST or any(max(len(s.find), len(s.replace)) > DESCRIPTION_MOST for s in swaps):
        raise Refused(f"at most {SWAPS_MOST} places at once, each with {DESCRIPTION_MOST} characters at the most")
    if not all(s.find for s in swaps):
        raise Refused("`find` is empty")


def _tags(tags: tuple[str, ...]) -> str:
    return "\n".join(tags)


def _plain(reason: str) -> str:
    if hidden_characters(reason) or "\n" in reason.strip():
        raise Refused("`reason` is one plain sentence, without hidden characters or line breaks")
    return reason.strip()[:REASON_MOST]


def _target(video: Video) -> str:
    return f"{video.text.title} ({video.privacy or 'unknown'}, {video.views:,} views)"


def picture_proof(video: Video, old: bytes, new: Shot, source: str, question: str, reason: str) -> Proof:
    """The window gets the very bytes: those that are kept, and those that are sent."""
    return Proof(
        question=question,
        target=_target(video),
        url=video.url,
        reason=_plain(reason),
        pictures=(
            Picture(
                before=base64.b64encode(old).decode(),
                after=base64.b64encode(new.data).decode(),
                about_before="Set by you" if video.own_picture else "Picked by YouTube out of the video",
                about_after=f"{new.size}, from {source}",
                remark=new.remark,
            ),
        ),
    )


def _seen_by(privacy: str, at: str) -> str:
    match privacy:
        case "private" if at:
            when = datetime.fromisoformat(at).astimezone()
            return f"private until {when:%A, %B} {when.day}, {when:%Y, %H:%M}, then public"
        case "private":
            return "private: only you can see it"
        case "unlisted":
            return "unlisted: whoever has the link can see it"
        case "public":
            return "public: everyone can see it"
    return privacy or "unknown"


def _same_time(one: str, other: str) -> bool:
    return one == other or bool(one and other and datetime.fromisoformat(one) == datetime.fromisoformat(other))


def _has_passed(at: str) -> bool:
    """YouTube takes a time that has passed for "now"."""
    return bool(at) and datetime.fromisoformat(at) < datetime.now(UTC) + timedelta(minutes=1)


def _planned(at: str) -> str:
    """A time by the user's clock, as YouTube wants it. One that has passed would mean "now"."""
    try:
        when = datetime.fromisoformat(at).astimezone(UTC)
    except (ValueError, OverflowError):
        raise Refused("`at` is a time by the user's clock, like 2026-12-31T18:00") from None
    if when < datetime.now(UTC) + SOON:
        raise Refused(f"`at` has to be at least {SOON.seconds // 60} minutes from now; leave it out for right away")
    return when.isoformat(timespec="seconds")


def _in_category(video: Video, text: VideoText) -> str:
    number = text.kept.get("categoryId", "")
    language = "" if video.text.spoken == text.spoken else f", spoken language {text.spoken}"
    return f"{CATEGORIES.get(number, f'category {number}')}{language} \u00b7 {video.text.title}"


def _moving(film: Film) -> Moving:
    return Moving(str(film.path), film.sha256, film.width, film.height, film.seconds)


def upload_proof(film: Film, text: VideoText, reason: str, *, for_kids: bool) -> Proof:
    category = text.kept.get("categoryId", "")
    written = text.kept.get("defaultLanguage", text.spoken)
    settings = (
        CATEGORIES.get(category, f"category {category}"),
        f"language {text.spoken}" if written == text.spoken else f"spoken language {text.spoken}, words in {written}",
        "made for kids" if for_kids else "not made for kids",
    )
    return Proof(
        question="Upload this video?",
        target="It goes up as private. Only you can see it until you publish it",
        url="",
        changes=tuple(
            Change(field, "", after)
            for field, after in (("Title", text.title), ("Description", text.description), ("Tags", _tags(text.tags)))
            if after
        ),
        reason=_plain(reason),
        video=NewVideo(
            about=film.about,
            settings=" \u00b7 ".join(settings),
            remark="The file says where it was filmed. YouTube gets to know that" if film.says_where else "",
        ),
        moving=_moving(film),
    )


def make_proof(video: Video, after: VideoText, question: str, reason: str) -> Proof:
    """What is shown comes out of the very object that is sent, and nothing that differs may be missing."""
    before = video.text
    fields = (
        Change("Title", before.title, after.title),
        Change("Description", before.description, after.description),
        Change("Tags", _tags(before.tags), _tags(after.tags)),
        Change("Spoken language", before.spoken or "not set", after.spoken or "not set"),
    )
    differ = (
        before.title != after.title,
        before.description != after.description,
        before.tags != after.tags,
        before.spoken != after.spoken,
    )
    rest = [{k: v for k, v in x.kept.items() if k != "defaultAudioLanguage"} for x in (before, after)]
    if rest[0] != rest[1] or any(d and c.before == c.after for d, c in zip(differ, fields, strict=True)):
        raise Refused("this change cannot be shown to the user, so it cannot be made")
    return Proof(
        question=question,
        target=_target(video),
        url=video.url,
        changes=tuple(c for d, c in zip(differ, fields, strict=True) if d),
        reason=_plain(reason),
    )


def _plainly(text: str) -> str:
    """Without the spaces and empty lines that make no difference to a reader."""
    lines = (" ".join(line.split()) for line in text.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _wish(video: Video, after: VideoText) -> str:
    """The same for the same words on the same video, however it is explained, and with a space more as well."""
    words = [video.id, _plainly(after.title), _plainly(after.description), *map(_plainly, after.tags)]
    return hashlib.sha256(json.dumps(words, ensure_ascii=True).encode()).hexdigest()


class Editor:
    def __init__(
        self,
        youtube: YouTube,
        desk: Desk,
        ledger: Ledger,
        archive: Archive,
        letters: Letters,
        most_a_day: int,
        pause: Callable[[float], None] = time.sleep,
    ) -> None:
        self.youtube = youtube
        self.archive = archive
        self.ledger = ledger
        self.letters = letters
        self._desk = desk
        self._most = most_a_day
        self._pause = pause
        self._seats = threading.Semaphore(WAITING_MOST)

    def edit_video(
        self,
        video_id: str,
        reason: str,
        check: Callable[[], None],
        *,
        title: str | None = None,
        description: str | None = None,
        swaps: tuple[Swap, ...] = (),
        tags: tuple[str, ...] | None = None,
    ) -> Done:
        self._may_write()
        if description is not None and swaps:
            raise Refused("either a new description or places to replace in the old one, not both")
        _fit(swaps)
        with self._turn(check):
            return self._edit(video_id, reason, check, title, description, swaps, tags)

    def _edit(
        self,
        video_id: str,
        reason: str,
        check: Callable[[], None],
        title: str | None,
        description: str | None,
        swaps: tuple[Swap, ...],
        tags: tuple[str, ...] | None,
    ) -> Done:
        video = self.youtube.video(video_id)
        old = video.text
        new = replace(
            old,
            title=old.title if title is None else title,
            description=swapped(old.description, swaps) if description is None else description,
            tags=old.tags if tags is None else tags,
        )
        return self._change("video_edit", video, new, "Change this video?", reason, check)

    def undo(self, change_id: str | None, reason: str, check: Callable[[], None]) -> Done:
        """Puts the words back that a change replaced. It is a change itself, and asked about like any other."""
        self._may_write()
        with self._turn(check):
            cutting = self._find(change_id)
            if not cutting.before:
                what = "a comment" if "comment" in cutting.after else "an upload"
                raise Refused(
                    f"change {cutting.id} was {what}, and Night Editor cannot delete. The user can do that "
                    "themselves on YouTube"
                )
            question = f"Take back the change of {cutting.at[:10]}?"
            if "categories" in cutting.before:
                return self._categories("undo", cutting.before["categories"], question, reason, check)
            video = self.youtube.video(cutting.video_id)
            if "visibility" in cutting.before:
                at = cutting.before.get("public from", "")
                at = "" if at and _has_passed(at) else at
                return self._visibility("undo", video, cutting.before["visibility"], at, question, reason, check)
            if "thumbnail" in cutting.before:
                if (old := self.archive.picture(cutting)) is None:
                    raise Refused(f"the picture from before change {cutting.id} is not in the archive any more")
                shot = drawn_anew(unfolded(old, least=1), short=video.short)
                return self._picture("undo", video, shot, "the archive, as YouTube showed it", question, reason, check)
            new = video.text.with_words_of(VideoText.from_snippet(cutting.before))
            return self._change("undo", video, new, question, reason, check)

    def set_picture(self, video_id: str, file: str, reason: str, check: Callable[[], None]) -> Done:
        self._may_write()
        with self._seat():
            plain = unfolded(read(file))  # before the turn: a picture can be made to take long
            with self._alone(check):
                video = self.youtube.video(video_id)
                shot = drawn_anew(plain, short=video.short)
                return self._picture("thumbnail_set", video, shot, file, "Change this video's picture?", reason, check)

    def upload(
        self,
        file: str,
        text: VideoText,
        reason: str,
        check: Callable[[], None],
        *,
        for_kids: bool = False,
        category: str | None = None,
    ) -> Done:
        """A new video, private. Who may see it is another question, asked by itself."""
        self._may_write()
        with self._seat():
            film = look_at(file, check)
            with self._alone(check):
                return self._upload(film, text, reason, check, for_kids=for_kids, category=category)

    def _upload(
        self,
        film: Film,
        text: VideoText,
        reason: str,
        check: Callable[[], None],
        *,
        for_kids: bool,
        category: str | None,
    ) -> Done:
        newest = self.youtube.videos(1)  # what is the same for all videos of a channel comes from there
        kept = {"categoryId": "22"} | (dict(newest[0].text.kept) if newest else {})
        if category is not None:
            kept["categoryId"] = next(k for k, name in CATEGORIES.items() if name == category)
        new = replace(text, kept=kept).with_a_spoken_language()
        if problems := new.problems():
            raise Refused("YouTube would not take this: " + "; ".join(problems))
        left = []

        def still_wanted() -> None:
            try:
                check()
            except BaseException:
                left.append(True)
                raise

        words = [film.sha256, *map(_plainly, (new.title, new.description, *sorted(new.tags))), for_kids]
        plan = _Plan(
            tool="video_upload",
            video=None,
            proof=upload_proof(film, new, reason, for_kids=for_kids),
            wish=hashlib.sha256(json.dumps([words, new.kept], sort_keys=True).encode()).hexdigest(),
            before={},
            after={"file": str(film.path), "sha256": film.sha256, **new.to_snippet()},
            new="video",
            is_still=lambda: True,  # the file is looked at while it is sent, up to its last byte
            write=lambda: self.youtube.upload(film, new, for_kids=for_kids, check=still_wanted),
            is_done=lambda now: now.text.reads_as(new) and now.privacy == "private",
            was_left=lambda: bool(left),
        )
        return self._carry_out(plan, check)

    def set_visibility(self, video_id: str, privacy: str, at: str, reason: str, check: Callable[[], None]) -> Done:
        self._may_write()
        if at and privacy != "public":
            raise Refused("`at` is for a video that shall be public from then on")
        planned = _planned(at) if at else ""
        with self._turn(check):
            video = self.youtube.video(video_id)
            if planned and video.privacy != "private":
                raise Refused(f"only a private video can go public later, and this one is {video.privacy}")
            privacy = "private" if planned else privacy
            question = "Change who can see this video?"
            return self._visibility("video_visibility", video, privacy, planned, question, reason, check)

    def _visibility(
        self, tool: str, video: Video, privacy: str, at: str, question: str, reason: str, check: Callable[[], None]
    ) -> Done:
        if video.privacy == privacy and _same_time(video.goes_public, at):
            raise Refused(f"nothing would change: the video is {_seen_by(privacy, at)}")
        before, after = _seen_by(video.privacy, video.goes_public), _seen_by(privacy, at)
        proof = Proof(
            question,
            _target(video),
            video.url,
            (Change("Visibility", before, after),),
            _plain(reason),
            still=self._still(video),
            moving=self._file_of(video),
            words=video.text.description,
        )
        plan = _Plan(
            tool=tool,
            video=video,
            proof=proof,
            wish=hashlib.sha256(f"{video.id} visibility {privacy} {at}".encode()).hexdigest(),
            before={"visibility": video.privacy} | ({"public from": video.goes_public} if video.goes_public else {}),
            after={"visibility": privacy} | ({"public from": at} if at else {}),
            is_still=lambda: (
                not _has_passed(at)
                and self._is_still(
                    video, lambda now: now.text == video.text and _same_time(now.goes_public, video.goes_public)
                )
            ),
            write=lambda: self.youtube.write_visibility(video, privacy, at),
            is_done=lambda now: (
                now.privacy == privacy and _same_time(now.goes_public, at) and now.settings == video.settings
            ),
        )
        return self._carry_out(plan, check)

    def _still(self, video: Video) -> str:
        """Its picture, to recognize it by. Without one the question can be asked as well."""
        try:
            shot = drawn_anew(unfolded(self.youtube.picture(video), least=1), short=video.short)
        except (YouTubeError, PictureError):
            return ""
        return base64.b64encode(shot.data).decode()

    def _file_of(self, video: Video) -> Moving | None:
        """The file a video was made from, if it was uploaded here and is still there, unchanged."""
        for entry in self.ledger:
            if (
                entry.event == "written"
                and entry.fields["tool"] == "video_upload"
                and entry.fields["video"] == video.id
            ):
                cutting = self.archive.get(str(entry.fields["change"]))
                try:
                    film = look_at(str(cutting.after["file"])) if cutting else None
                except FileError:
                    return None
                return _moving(film) if film and cutting and film.sha256 == cutting.after["sha256"] else None
        return None

    def set_category(self, video_ids: tuple[str, ...], category: str, reason: str, check: Callable[[], None]) -> Done:
        """One question for many videos: 24 windows with the same question would not be read."""
        self._may_write()
        ids = tuple(dict.fromkeys(video_ids))
        if not 0 < len(ids) <= VIDEOS_MOST:
            raise Refused(f"between 1 and {VIDEOS_MOST} videos at once")
        number = next(k for k, name in CATEGORIES.items() if name == category)
        with self._turn(check):
            question = "Change the category of these videos?" if len(ids) > 1 else "Change this video's category?"
            return self._categories("video_category", dict.fromkeys(ids, number), question, reason, check)

    def _categories(
        self, tool: str, wanted: Mapping[str, str], question: str, reason: str, check: Callable[[], None]
    ) -> Done:
        pairs = [
            (v, replace(v.text, kept={**v.text.kept, "categoryId": wanted[v.id]}).with_a_spoken_language())
            for v in self.youtube.some(list(wanted))
            if v.text.kept.get("categoryId") != wanted[v.id]
        ]
        if not pairs:
            raise Refused("nothing would change: they are in that category already")
        lines = (
            "\n".join(_in_category(v, text(v, new)) for v, new in pairs)
            for text in (lambda v, _: v.text, lambda _, n: n)
        )
        many = "1 video" if len(pairs) == 1 else f"{len(pairs)} videos"
        proof = Proof(question, f"{many} of your channel", "", (Change("Category", *lines),), _plain(reason))
        ids = [v.id for v, _ in pairs]

        def write() -> str:
            for done, (video, new) in enumerate(pairs):
                try:
                    check()
                    self.youtube.write_text(video, new)
                except YouTubeError as error:
                    if not done:
                        raise
                    raise NoAnswer(f"{done} of {len(pairs)} were changed, then: {error}") from error
            return ids[0]

        def all_done(_: Video) -> bool:
            return all(now.text.reads_as(new) for now, (_, new) in zip(self.youtube.some(ids), pairs, strict=True))

        plan = _Plan(
            tool=tool,
            video=pairs[0][0],
            proof=proof,
            wish=hashlib.sha256(
                json.dumps(["category", {i: wanted[i] for i in ids}], sort_keys=True).encode()
            ).hexdigest(),
            before={"categories": {v.id: v.text.kept.get("categoryId", "") for v, _ in pairs}},
            after={"categories": {i: wanted[i] for i in ids}},
            is_still=lambda: [now.text for now in self.youtube.some(ids)] == [v.text for v, _ in pairs],
            write=write,
            is_done=all_done,
        )
        return self._carry_out(plan, check)

    def write_comment(self, video_id: str, text: str, answers: str, reason: str, check: Callable[[], None]) -> Done:
        """A comment under one of the user's own videos, or with `answers` an answer to that one there."""
        text = text.replace("\r\n", "\n").strip()
        if wrong := problems(text):
            raise Refused("YouTube would not take this: " + "; ".join(wrong))
        with self._turn(check):
            return self._comment(video_id, text, answers, reason, check)

    def _comment(self, video_id: str, text: str, answers: str, reason: str, check: Callable[[], None]) -> Done:
        me = self._may_write()
        video = self.youtube.video(video_id)
        if video.privacy == "private":
            raise Refused("YouTube takes no comments under a private video")
        thread = thread_of(answers)
        wish = hashlib.sha256(json.dumps(["comment", video.id, thread, bare(text)]).encode()).hexdigest()
        if any(entry.fields.get("wish") == wish for entry in self.ledger.made()):  # YouTube may not show it yet
            raise Refused(
                "that very comment was sent there before, or perhaps sent. Look at the `comments`. If the user wants "
                "to say it once more, it needs other words"
            )

        def look() -> tuple[Comment | None, bool]:
            """What is answered, as it is now, and whether the channel has said the same there already."""
            said, there = self._answered(video, answers) if answers else (None, self._under(video))
            return said, any(_is_that(c, me.id, text) for c in there)

        said, already = look()
        if already:
            raise Refused("your channel has written that very comment there already")
        proof = Proof(
            question="Send this answer?" if said else "Write this comment?",
            target=f"As {me.title}, under {_target(video)}",
            url=video.url,
            changes=(Change("Answer" if said else "Comment", "", text),),
            reason=_plain(reason),
            still=self._still(video),
            answers=f"{said.author}, {said.at[:10]}:\n{said.words}" if said else "",
        )
        made: dict[str, str] = {}

        def write() -> str:
            made["comment"] = self.youtube.write_comment(video, text, thread)
            return video.id

        def is_done(_: Video) -> bool:
            if "comment" in made:
                return _is_that(self.youtube.comment(made["comment"]), me.id, text)
            now = self.youtube.thread(answers).replies if answers else self._under(video)
            found = next((c for c in now if _is_that(c, me.id, text)), None)
            if found:
                made["comment"] = found.id
            return found is not None

        plan = _Plan(
            tool="comment_write",
            video=video,
            proof=proof,
            wish=wish,
            before={},
            after={"comment": text} | ({"answers": answers} if answers else {}),
            # Somebody could write another comment into theirs while the answer to it is being read.
            is_still=lambda: (
                look() == (said, False)
                and self.youtube.writer().id == me.id
                and self._is_still(video, lambda now: now.text.title == video.text.title)
            ),
            write=write,
            is_done=is_done,
            new="comment",
            made=made,
            answers=seal(said) if said else "",
        )
        try:
            return self._carry_out(plan, check)
        except NeedsNoAnswer:
            if said:
                with suppress(LettersError):  # without a memory it only comes up again
                    self.letters.needs_no_answer(said)
            raise

    def put_away(self, comments: list[str], days: int, reason: str) -> list[str]:
        """Comments that need no answer, or with `days` none before then. Nothing changes on YouTube, so nobody is
        asked; but it stands in the log."""
        why = _plain(reason)
        self.ledger.verify()
        due = self.letters.now() + timedelta(days=days) if days else None
        if found := self.letters.put_away(comments, due):
            until = {"until": due.isoformat(timespec="seconds")} if due else {}
            self.ledger.append("put away", comments=len(found), state="later" if due else "done", why=why, **until)
        return found

    def _under(self, video: Video) -> tuple[Comment, ...]:
        return tuple(self.youtube.comments(video.id, 100, replies=False))

    def _answered(self, video: Video, comment_id: str) -> tuple[Comment, tuple[Comment, ...]]:
        """The comment that is answered, and all answers that are there."""
        thread = self.youtube.thread(comment_id)
        found = next((c for c in thread.thread if c.id == comment_id), None)
        if thread.video_id != video.id or found is None:
            raise Refused("that comment is not under this video, or not any more")
        return replace(found, likes=0, liked=False, many_replies=0, replies=()), thread.replies

    @contextmanager
    def _turn(self, check: Callable[[], None]) -> Iterator[None]:
        """One change at a time, from the first look to the last, for all sessions of this user. Otherwise many calls at
        once would all pass the checks before any of them has left a trace in the log."""
        with self._seat(), self._alone(check):
            yield

    @contextmanager
    def _seat(self) -> Iterator[None]:
        """For all that may take a while: each call has a thread, and some have to be left for reading."""
        if not self._seats.acquire(blocking=False):
            raise Refused(f"{WAITING_MOST} changes are waiting already. Send them one after the other")
        try:
            yield
        finally:
            self._seats.release()

    @contextmanager
    def _alone(self, check: Callable[[], None]) -> Iterator[None]:
        turn = FileLock(self.ledger.path.with_suffix(".turn"), thread_local=False)
        end = time.monotonic() + WAIT_FOR_A_TURN
        while True:
            check()
            try:
                turn.acquire(timeout=0.2)
                break
            except Timeout:
                if time.monotonic() > end:
                    raise Refused("another question has been open for a long time; nothing was changed") from None
        try:
            yield
        finally:
            turn.release()

    def changes(self, many: int) -> list[Cutting]:
        """The changes that were made, newest first."""
        made = [str(e.fields["change"]) for e in self.ledger.made()]
        # A new video has its id only after the upload, so that one stands in the log and not in the archive.
        ids = {e.fields["change"]: str(e.fields["video"]) for e in self.ledger if e.event == "written"}
        found = (c for change_id in reversed(made) if (c := self.archive.get(change_id)))
        return [replace(c, video_id=ids.get(c.id, c.video_id)) for c in islice(found, many)]

    def _may_write(self) -> Channel:
        """In whose name. What is read and what is changed has to be the same channel."""
        if not self.youtube.can_write:
            raise Refused(_READ_ONLY)
        reads, writes = self.youtube.channel(), self.youtube.writer()
        if reads.id != writes.id:
            raise Refused(
                f"the two sign-ins are for two channels: it reads {reads.title} and would change {writes.title}. The "
                "user can sign in again in a terminal, with the same channel both times: night-editor login, and "
                "night-editor login --write"
            )
        return writes

    def _find(self, change_id: str | None) -> Cutting:
        made = self.changes(MANY)
        cutting = next((c for c in made if change_id in (None, c.id)), None)
        if cutting is None:
            raise Refused(f"there is no change {change_id}" if change_id else "nothing has been changed yet")
        return cutting

    def _change(
        self, tool: str, video: Video, new: VideoText, question: str, reason: str, check: Callable[[], None]
    ) -> Done:
        if new.words == video.text.words:
            raise Refused("nothing would change: the video already says that")
        new = new.with_a_spoken_language()
        if problems := new.problems():
            raise Refused("YouTube would not take this: " + "; ".join(problems))
        plan = _Plan(
            tool=tool,
            video=video,
            proof=make_proof(video, new, question, reason),
            wish=_wish(video, new),
            before=video.text.to_snippet(),
            after=new.to_snippet(),
            is_still=lambda: self._is_still(video, lambda now: now.text == video.text),
            write=lambda: self.youtube.write_text(video, new),
            is_done=lambda now: now.text.reads_as(new),
        )
        return self._carry_out(plan, check)

    def _picture(
        self, tool: str, video: Video, new: Shot, source: str, question: str, reason: str, check: Callable[[], None]
    ) -> Done:
        if not video.processed:
            raise Refused("YouTube is still working on this video. It takes a picture only afterwards; try again later")
        old = self.youtube.picture(video)
        proof = picture_proof(video, old, new, source, question, reason)
        (shown,) = proof.pictures

        def same(now: Video) -> bool:
            """Of a new video YouTube picks one picture after the other, by itself. That is nobody's change."""
            picked = not video.own_picture and not now.own_picture
            return picked or self.youtube.picture(now) == old

        plan = _Plan(
            tool=tool,
            video=video,
            proof=proof,
            wish=hashlib.sha256(f"{video.id} picture ".encode() + new.data).hexdigest(),
            before={"thumbnail": shown.about_before},
            after={"thumbnail": shown.about_after},
            is_still=lambda: self._is_still(video, same),
            write=lambda: self.youtube.write_picture(video, new.data),
            is_done=lambda now: self.youtube.picture(now) != old,  # YouTube draws its own sizes from ours
            old_picture=old,
        )
        return self._carry_out(plan, check)

    def answers_sent(self) -> list[Sent]:
        """Those that went out through here, and those that perhaps did. Each is in the log and the archive since before
        it was sent. Without a log nobody knows, and they are taken for ones written by hand."""
        sent = []
        try:
            ids = {e.fields["change"]: str(e.fields.get("comment", "")) for e in self.ledger if e.event == "written"}
            for e in self.ledger.made():
                if e.fields["tool"] != "comment_write" or not (cutting := self.archive.get(str(e.fields["change"]))):
                    continue
                if letter := str(cutting.after.get("answers", "")):
                    at = as_written(datetime.fromisoformat(e.at))
                    sent.append(Sent(letter, str(cutting.after.get("comment", "")), at, ids.get(cutting.id, "")))
        except (LedgerBroken, OSError, ValueError, TypeError, KeyError):
            return []
        return sent

    def _is_still(self, video: Video, same: Callable[[Video], bool]) -> bool:
        now = self.youtube.video(video.id)
        return now.privacy == video.privacy and same(now)

    def _carry_out(self, plan: _Plan, check: Callable[[], None]) -> Done:
        """The one way: limits, question, second look, archive, writing, reading back."""
        if (done := self.ledger.made_today()) >= self._most:
            raise Refused(f"{done} changes were made today, and the user allows {self._most} a day")
        if self.ledger.happened_today("answered", wish=plan.wish, answer=Answer.NO.value):
            raise Refused("the user has said no to this very change today. It is not asked again")
        if plan.answers and self.ledger.happened_today("answered", answers=plan.answers, answer=Answer.DONE.value):
            raise Refused("the user has said today that this comment needs no answer. It is not asked again")
        if (asked := self.ledger.count_today("asked")) >= self._most * ASKS_FOR_A_CHANGE:
            raise Refused(f"the user was asked {asked} times today. That is enough for one day")

        about = {
            "tool": plan.tool,
            "video": plan.video.id if plan.video else "",
            "proof": plan.proof.fingerprint,
            "wish": plan.wish,
        } | ({"answers": plan.answers} if plan.answers else {})
        self._ask(plan.proof, about, check)
        if not plan.is_still():
            self.ledger.append("not written", **about, why="changed meanwhile")
            raise Refused(
                "while the question was open, what it is about was changed, or its time has passed. Nothing was "
                "written. Read it again first"
            )
        return self._write(plan, about)

    def _ask(self, proof: Proof, about: dict[str, str], check: Callable[[], None]) -> None:
        """Comes back after a yes, and only then."""
        fields = [c.field for c in proof.changes] + ["Picture"] * len(proof.pictures)
        self.ledger.append("asked", **about, fields=fields)
        try:
            answer = self._desk.ask(proof, check)
        except BaseException:
            self.ledger.append("given up", **about)
            raise
        self.ledger.append("answered", **about, answer=answer.value)
        if answer is Answer.DONE:
            raise NeedsNoAnswer(_no(answer))
        if answer is not Answer.YES:
            raise Refused(_no(answer))

    def _write(self, plan: _Plan, about: dict[str, str]) -> Done:
        cutting = self.archive.keep(about["video"], plan.before, plan.after, plan.old_picture)
        about = {**about, "change": cutting.id}
        self.ledger.append("writing", **about)
        lost: NoAnswer | None = None
        try:
            about["video"] = plan.write()
        except NoAnswer as error:  # it may have arrived all the same, so look before anything is said
            lost = error
        except YouTubeError as error:
            self.ledger.append("not written", **about, why=str(error))
            raise
        except BaseException:
            if plan.was_left():
                self.ledger.append("not written", **about, why="given up")
            raise
        else:
            self.ledger.append("written", **about, **plan.made)
            if plan.video and plan.old_picture is not None:  # there is nothing to compare it with, letter by letter
                return Done(cutting.id, plan.video, "sent as approved")

        tries, wait = (READ_BACK_TRIES_UPLOAD, UPLOAD_PAUSE) if plan.new == "video" else (READ_BACK_TRIES, 1)
        after, done = self._read_back(about["video"], plan.is_done, tries, wait) if about["video"] else (None, False)
        if after is not None and done:
            if lost:
                self.ledger.append("written", **about, **plan.made, why=str(lost))
            return Done(cutting.id, after, comment=plan.made.get("comment", ""))
        if lost:
            self.ledger.append("perhaps written", **about, why=str(lost))
            where = {"video": "Look at the newest `videos`", "comment": "Look at the `comments`"}.get(
                plan.new, "Read the video again"
            )
            raise Refused(
                f"it is not clear whether YouTube took change {cutting.id} ({lost}). {where} in a minute, tell the "
                f"user, and {plan.way_out}"
            ) from lost
        if after is None:
            self.ledger.append("not read back", **about)
            raise Refused(
                f"change {cutting.id} was written, but {_what(plan, about['video'])} could not be read afterwards. "
                "Tell the user, and read it again in a minute"
            )
        self.ledger.append("not as approved", **about)
        raise Refused(
            f"YouTube took change {cutting.id}, but {_what(plan, after.id)} does not read as approved. Tell the user, "
            f"show them how it is now, and {plan.way_out}"
        )

    def _read_back(
        self, video_id: str, is_done: Callable[[Video], bool], tries: int, wait: float
    ) -> tuple[Video | None, bool]:
        """The video as it is after the change, and whether that is what was approved. YouTube can take a moment to
        show what it has just accepted."""
        now = None
        for turn in range(1 + tries):
            if turn:
                self._pause(wait)
            try:
                seen = self.youtube.video(video_id)
                done = is_done(seen)
                now = seen  # only what could be looked at whole says anything
                if done:
                    return now, True
            except YouTubeError:
                continue
        return now, False


def _what(plan: _Plan, video_id: str) -> str:
    return "the comment" if plan.new == "comment" else f"the video {video_id}"


def _is_that(comment: Comment, channel_id: str, text: str) -> bool:
    return comment.author_id == channel_id and bare(comment.text) == bare(text)


def _no(answer: Answer) -> str:
    match answer:
        case Answer.NO:
            return "the user said no. Do not ask for the same change again; ask them what they would like instead"
        case Answer.DONE:
            return "the user said that this comment needs no answer. It is put away: do not offer another one"
        case Answer.NOBODY:
            return "nobody answered, so nothing was changed. Ask the user whether they are there before you try again"
        case Answer.ASLEEP:
            return (
                "the time ran out while Yes was still asleep, so nothing was changed. It wakes up only when everything "
                "has been on the screen: perhaps the user was away, perhaps they could not get it to wake. Ask them "
                "what the line at the bottom left of the window said"
            )
        case _:
            return (
                "the question could not be shown on the screen, so nothing was changed. "
                "The user can try it with: night-editor demo"
            )
