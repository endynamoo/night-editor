"""The one way a change can take: read, show, ask, look again, keep the old, write, read back."""

from __future__ import annotations

import difflib
import hashlib
import json
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import Literal

from filelock import FileLock, Timeout

from night_editor.archive import Archive, Cutting
from night_editor.desk import Answer, Desk
from night_editor.errors import NightEditorError
from night_editor.ledger import Ledger
from night_editor.proof import Change, Proof
from night_editor.text import hidden_characters
from night_editor.youtube import ChangedMeanwhile, Video, VideoText, YouTube, YouTubeError

REASON_MOST = 300
READ_BACK_TRIES = 4
MANY = 10_000
WRITTEN = ("written", "perhaps written")
WAIT_FOR_A_TURN = 600  # seconds, while another question is open
ASKS_FOR_A_CHANGE = 2  # so many questions for each change a day allows: nobody is asked until they are tired

_READ_ONLY = (
    "this computer may only read the channel. The user can allow changes in a terminal: night-editor login --write"
)


class Refused(NightEditorError):
    """The change was not made. The text tells the model why, and whether asking again makes sense."""


@dataclass(frozen=True, slots=True)
class Swap:
    """One place in a long description: this text, once in there, becomes that."""

    find: str
    replace: str


@dataclass(frozen=True, slots=True)
class Done:
    change_id: str
    video: Video
    state: Literal["as approved"] = "as approved"


def swapped(text: str, swaps: tuple[Swap, ...]) -> str:
    for swap in swaps:
        if not swap.find:
            raise Refused("`find` is empty")
        if (n := text.count(swap.find)) != 1:
            close = difflib.get_close_matches(swap.find, text.split("\n"), n=1, cutoff=0.6)
            hint = f"; the closest line is {close[0]!r}" if n == 0 and close else ""
            raise Refused(f"{swap.find[:80]!r} is in the description {n} times, it has to be there once{hint}")
        text = text.replace(swap.find, swap.replace)
    return text


def _tags(tags: tuple[str, ...]) -> str:
    return "\n".join(tags)


def make_proof(video: Video, after: VideoText, question: str, reason: str) -> Proof:
    """What is shown comes out of the very object that is sent, and nothing that differs may be missing."""
    before = video.text
    if hidden_characters(reason) or "\n" in reason.strip():
        raise Refused("`reason` is one plain sentence, without hidden characters or line breaks")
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
        target=f"{before.title} ({video.privacy or 'unknown'}, {video.views:,} views)",
        url=video.url,
        changes=tuple(c for d, c in zip(differ, fields, strict=True) if d),
        reason=reason.strip()[:REASON_MOST],
    )


def _wish(video: Video, after: VideoText) -> str:
    """The same for the same words on the same video, however it is explained."""
    text = json.dumps([video.id, *after.words], ensure_ascii=True)
    return hashlib.sha256(text.encode()).hexdigest()


class Editor:
    def __init__(
        self,
        youtube: YouTube,
        desk: Desk,
        ledger: Ledger,
        archive: Archive,
        most_a_day: int,
        pause: Callable[[float], None] = time.sleep,
    ) -> None:
        self.youtube = youtube
        self.archive = archive
        self.ledger = ledger
        self._desk = desk
        self._most = most_a_day
        self._pause = pause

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
            video = self.youtube.video(cutting.video_id)
            new = video.text.with_words_of(VideoText.from_snippet(cutting.before))
            return self._change("undo", video, new, f"Take back the change of {cutting.at[:10]}?", reason, check)

    @contextmanager
    def _turn(self, check: Callable[[], None]) -> Iterator[None]:
        """One change at a time, from the first look to the last, for all sessions of this user. Otherwise many calls at
        once would all pass the checks before any of them has left a trace in the log."""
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
        made = [str(e.fields["change"]) for e in self.ledger if e.event in WRITTEN]
        return [c for change_id in reversed(made) if (c := self.archive.get(change_id))][:many]

    def _may_write(self) -> None:
        if not self.youtube.can_write:
            raise Refused(_READ_ONLY)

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
        proof = make_proof(video, new, question, reason)
        if (done := sum(self.ledger.count_today(event) for event in WRITTEN)) >= self._most:
            raise Refused(f"{done} changes were made today, and the user allows {self._most} a day")

        wish = _wish(video, new)
        if self.ledger.happened_today("answered", wish=wish, answer=Answer.NO.value):
            raise Refused("the user has said no to this very change today. It is not asked again")
        if (asked := self.ledger.count_today("asked")) >= self._most * ASKS_FOR_A_CHANGE:
            raise Refused(f"the user was asked {asked} times today. That is enough for one day")

        about = {"tool": tool, "video": video.id, "proof": proof.fingerprint, "wish": wish}
        self.ledger.append("asked", **about, fields=[c.field for c in proof.changes])
        try:
            answer = self._desk.ask(proof, check)
        except BaseException:
            self.ledger.append("given up", **about)
            raise
        self.ledger.append("answered", **about, answer=answer.value)
        if answer is not Answer.YES:
            raise Refused(_no(answer))

        if self.youtube.video(video.id).text != video.text:
            self.ledger.append("not written", **about, why="changed meanwhile")
            raise Refused(
                "the video was changed while the question was open, so nothing was written. Read it again first"
            )
        cutting = self.archive.keep(video.id, video.text.to_snippet(), new.to_snippet())
        self.ledger.append("writing", **about, change=cutting.id)
        try:
            self.youtube.write_text(video, new)
        except ChangedMeanwhile as error:
            self.ledger.append("not written", **about, change=cutting.id, why="changed meanwhile")
            raise Refused(str(error)) from error
        except YouTubeError as error:
            self._after_an_error(video, new, cutting, about, error)
        else:
            self.ledger.append("written", **about, change=cutting.id)

        now = self._read_back(video.id, new)
        if now.text != new:
            self.ledger.append("not as approved", **about, change=cutting.id)
            raise Refused(
                f"YouTube took change {cutting.id}, but the video does not read as approved. Tell the user, "
                "show them the video as it is now, and offer to undo it"
            )
        return Done(cutting.id, now)

    def _after_an_error(
        self, video: Video, new: VideoText, cutting: Cutting, about: dict[str, str], error: YouTubeError
    ) -> None:
        """An answer that got lost does not mean that nothing was written. So look, before anything is said."""
        try:
            now = self.youtube.video(video.id).text
        except YouTubeError:
            now = None
        if now == video.text:
            self.ledger.append("not written", **about, change=cutting.id, why=str(error))
            raise error
        self.ledger.append("written" if now == new else "perhaps written", **about, change=cutting.id, why=str(error))
        if now != new:
            raise Refused(
                f"it is not clear whether YouTube took change {cutting.id} ({error}). Read the video again, "
                "tell the user, and offer to undo it"
            ) from error

    def _read_back(self, video_id: str, expected: VideoText) -> Video:
        """YouTube can take a moment to show what it has just accepted."""
        now = self.youtube.video(video_id)
        for _ in range(READ_BACK_TRIES):
            if now.text == expected:
                break
            self._pause(1)
            now = self.youtube.video(video_id)
        return now


def _no(answer: Answer) -> str:
    match answer:
        case Answer.NO:
            return "the user said no. Do not ask for the same change again; ask them what they would like instead"
        case Answer.NOBODY:
            return "nobody answered, so nothing was changed. Ask the user whether they are there before you try again"
        case _:
            return (
                "the question could not be shown on the screen, so nothing was changed. "
                "The user can try it with: night-editor demo"
            )
