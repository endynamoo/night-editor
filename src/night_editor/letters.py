"""Letters to the editor: which comments are dealt with, so that nobody is asked about them twice.

A small database on this computer. It has ids, times and what became of each comment, and never a word or a name of what
somebody wrote: those stay at YouTube. No safeguard leans on it. If it is lost, every comment is new again, and every
answer still opens its window.
"""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Callable, Iterable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final, Literal

from filelock import FileLock, Timeout

from night_editor.comment import Comment, bare, thread_of
from night_editor.errors import NightEditorError

# "old": from before a pause so long that nobody knows any more whether it was dealt with. It was shown, though.
State = Literal["open", "later", "done", "answered", "old"]

KEPT: Final = timedelta(days=30)  # YouTube's rule: what a program keeps for longer, it has to have looked up again
STALE: Final = timedelta(days=7)  # until all answers of a long thread are read again, though their number is the same
OVERDUE: Final = timedelta(days=14)  # by then at the latest: after 30 days all of it would be new
SHOWS_LATE: Final = timedelta(days=1)  # YouTube may take a while to list an answer; until then we take our word for it
_VERSION: Final = 1
_BUSY: Final = 10  # seconds, while another session writes
_ORDER: Final[tuple[State, ...]] = ("open", "later", "done", "old", "answered")  # what a thread is, by what is in it
_TABLES: Final = (
    "CREATE TABLE thread (id TEXT PRIMARY KEY, replies INTEGER NOT NULL, state TEXT NOT NULL, due TEXT NOT NULL, "
    "ours TEXT NOT NULL, read TEXT NOT NULL) WITHOUT ROWID",
    "CREATE TABLE letter (id TEXT PRIMARY KEY, seal TEXT NOT NULL, state TEXT NOT NULL, due TEXT NOT NULL, "
    "since TEXT NOT NULL, thread TEXT NOT NULL, at TEXT NOT NULL, read TEXT NOT NULL) WITHOUT ROWID",
    "CREATE TABLE looked (at TEXT NOT NULL, all_shown_before TEXT NOT NULL)",
    f"PRAGMA user_version = {_VERSION}",
)


class LettersError(NightEditorError):
    """The memory cannot be used. Everything works without it, only that comments come up again."""


@dataclass(frozen=True, slots=True)
class _Thread:
    replies: int
    state: State
    due: str  # when something in it comes back
    ours: str  # when the channel's last word in it was written
    read: str  # when all of it was read


@dataclass(frozen=True, slots=True)
class _Letter:
    seal: str
    state: State
    due: str
    since: str  # answers from before this do not count: the user wanted to come back to it


@dataclass(frozen=True, slots=True)
class Sent:
    """An answer that went out through here, or was about to. It settles the one comment that stood in the window."""

    letter: str
    words: str
    at: str
    comment: str = ""  # its own id, if YouTube has told it

    def is_that(self, comment: Comment) -> bool:
        return comment.id == self.comment if self.comment else bare(comment.text) == bare(self.words)


@dataclass(frozen=True, slots=True)
class Sorted:
    """A thread, and what became of each comment in it that is not the channel's own."""

    thread: Comment
    ours: str
    states: dict[str, State]
    new: frozenset[str]  # open, and not shown before
    unproven: frozenset[str]  # answered, but YouTube does not show the answer yet

    @property
    def open(self) -> tuple[Comment, ...]:
        return tuple(c for c in self.thread.thread if self.states.get(c.id) == "open")

    @property
    def state(self) -> State:
        return next((s for s in _ORDER if s in self.states.values()), "answered")


@dataclass(slots=True)
class Memory:
    """All that is known, read once for one look at the channel."""

    now: str
    stale: str = ""  # what was read before this has to be read again
    overdue: str = ""
    just_sent: str = ""
    threads: dict[str, _Thread] = field(default_factory=dict)
    letters: dict[str, _Letter] = field(default_factory=dict)
    sent: list[Sent] = field(default_factory=list)  # out of the log
    lost_before: str = ""  # what is older was shown, and what became of it had to be forgotten

    def urgency(self, thread: Comment, me: str) -> int | None:
        """Whether a thread that came without all its answers has to be read whole, and how soon: 0 if there is
        something new, 1 if something is open, 2 if it is only time to look again. This goes by the number of answers,
        and by those that did come."""
        known = self.threads.get(thread.id)
        if known is None or known.replies != thread.many_replies:
            return 0
        if any(c.author_id != me and self._known(c) is None for c in thread.thread):
            return 0
        if known.state == "open" or (known.state == "later" and known.due <= self.now):
            return 1
        return 2 if known.read < self.stale else None

    def is_overdue(self, thread: Comment) -> bool:
        known = self.threads.get(thread.id)
        return known is not None and known.read < self.overdue

    def sort(self, thread: Comment, me: str) -> Sorted:
        """What is open in a thread that has all its answers with it."""
        ours = sorted((c for c in thread.thread if c.author_id == me), key=lambda c: c.at)
        theirs = {c.id: c for c in thread.thread if c.author_id != me}
        sent = [s for s in self.sent if thread_of(s.letter) == thread.id]  # what it was for may be deleted
        by_hand = max((c.at for c in ours if not any(s.is_that(c) for s in sent)), default="")
        answers = {s.letter: c.at for c in ours for s in sent if s.is_that(c)}

        known, last = self.threads.get(thread.id), ours[-1].at if ours else ""
        states = {own: self._state(c, known, by_hand, last, answers.get(own, "")) for own, c in theirs.items()}
        fresh = {
            s.letter for s in sent if s.letter in theirs and s.at > max(self.just_sent, self._since(theirs[s.letter]))
        }
        unproven = frozenset(own for own in fresh if states[own] == "open")
        states |= dict.fromkeys(unproven, "answered")
        new = frozenset(own for own, c in theirs.items() if states[own] == "open" and self._known(c) is None)
        return Sorted(thread, last, states, new, unproven)

    def _known(self, comment: Comment) -> _Letter | None:
        """YouTube lets people rewrite a comment. Then it is another one."""
        letter = self.letters.get(comment.id)
        return letter if letter and letter.seal == seal(comment) else None

    def _since(self, comment: Comment) -> str:
        letter = self._known(comment)
        return max(comment.edited, letter.since if letter else "")

    def _state(self, comment: Comment, thread: _Thread | None, by_hand: str, last: str, answered: str) -> State:
        letter = self._known(comment)
        there_still = last >= comment.at  # unless the user has deleted their answer
        if letter and (letter.state in {"done", "old"} or (letter.state == "answered" and there_still)):
            return letter.state
        # Whoever writes in a thread has read what stood there. Only a word newer than the last one we knew says so: a
        # comment YouTube had held back shows up late, behind an answer that was not meant for it.
        read = comment.edited < by_hand and (thread is None or thread.ours < by_hand)
        if read or answered > self._since(comment):
            return "answered"
        if letter and letter.state == "later" and letter.due > self.now:
            return "later"
        if comment.id not in self.letters and comment.edited < self.lost_before:
            return "old"
        return "open"


def seal(comment: Comment) -> str:
    """This comment in this wording: to notice that it was rewritten, without keeping what it says."""
    said = f"{comment.id}\n{comment.picture}\n{bare(comment.text)}"
    return hashlib.sha256(said.encode("utf-8", "surrogatepass")).hexdigest()[:16]


def as_written(when: datetime) -> str:
    """A time the way YouTube writes it, so that two can be compared as they are."""
    return when.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class Letters:
    """One file for all sessions of this user. Each step is one transaction, so two at once do not trip over each
    other."""

    def __init__(self, path: Path, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self.path = path
        self.now = now

    # --- The file ----------------------------------------------------------------------------------------------------

    @contextmanager
    def _open(self) -> Iterator[sqlite3.Connection]:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with closing(self._connected()) as base, base:
                base.execute("BEGIN IMMEDIATE")
                (version,) = base.execute("PRAGMA user_version").fetchone()
                if version == 0 and base.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] == 0:
                    for table in _TABLES:
                        base.execute(table)
                elif version != _VERSION:
                    raise sqlite3.OperationalError(f"{self.path} is of another program or version")
                yield base
        except (sqlite3.Error, OSError, Timeout) as error:
            raise LettersError(f"the memory of comments cannot be used: {error}") from error

    def _connected(self) -> sqlite3.Connection:
        """What is no database, or a damaged one, is put aside. Nothing is lost with it but the memory."""
        try:
            return self._sound()
        except sqlite3.OperationalError:  # busy, or no right to write there: that says nothing about the file
            raise
        except sqlite3.DatabaseError:
            return self._mended()

    def _mended(self) -> sqlite3.Connection:
        with FileLock(self.path.with_suffix(".lock"), timeout=_BUSY):
            try:
                return self._sound()  # another session was faster
            except sqlite3.OperationalError:
                raise
            except sqlite3.DatabaseError:
                self.path.replace(self._aside)
                self._journal.unlink(missing_ok=True)  # it would be written into the new one
                return self._sound()

    @property
    def _journal(self) -> Path:
        return self.path.with_name(f"{self.path.name}-journal")

    @property
    def _aside(self) -> Path:
        return self.path.with_suffix(".broken")

    def _sound(self) -> sqlite3.Connection:
        base = sqlite3.connect(self.path, timeout=_BUSY, isolation_level=None)
        try:
            base.execute("PRAGMA secure_delete = ON")  # what is deleted does not stay readable in the file
            (word,) = base.execute("PRAGMA integrity_check(1)").fetchone()
        except sqlite3.Error:
            base.close()  # Windows moves no file that somebody holds
            raise
        if word != "ok":
            base.close()
            raise sqlite3.DatabaseError(word)
        return base

    def forget(self) -> bool:
        """All of it."""
        try:
            was_there = self.path.exists()
            for path in (self.path, self._journal, self._aside, self.path.with_suffix(".lock")):
                path.unlink(missing_ok=True)
        except OSError as error:
            raise LettersError(f"{self.path} cannot be deleted: {error}") from error
        return was_there

    # --- One look at the channel -------------------------------------------------------------------------------------

    def recall(self) -> Memory:
        """What is known, but for what was not looked up again for too long."""
        now = self.now()
        too_old = as_written(now - KEPT)
        memory = Memory(
            now=as_written(now),
            stale=as_written(now - STALE),
            overdue=as_written(now - OVERDUE),
            just_sent=as_written(now - SHOWS_LATE),
        )
        with self._open() as base:
            base.execute("DELETE FROM thread WHERE read < ?", (too_old,))
            base.execute("DELETE FROM letter WHERE read < ? OR thread NOT IN (SELECT id FROM thread)", (too_old,))
            if self._aside.is_file() and self._aside.stat().st_mtime < (now - KEPT).timestamp():
                self._aside.unlink()
            for at, all_shown_before in base.execute("SELECT at, all_shown_before FROM looked"):
                memory.lost_before = all_shown_before if at < too_old else ""
            memory.threads, memory.letters = _threads_in(base), _letters_in(base)
        return memory

    def keep(self, memory: Memory, found: Iterable[Sorted], shown: set[str], whole: str | None) -> None:
        """What a look has found. Only the comments that were `shown` count as seen; the rest is new the next time as
        well. `whole`: if it was at the whole channel, the time until which nothing can have been missed."""
        found = list(found)
        with self._open() as base:
            threads, letters = _threads_in(base), _letters_in(base)
            for one in found:
                self._keep(base, memory, one, shown, threads, letters)
            if whole is None:
                return
            unseen = [c.at for one in found for c in one.open if c.id not in shown]
            later = [at for (at,) in base.execute("SELECT at FROM letter WHERE state = 'later'")]
            base.execute("DELETE FROM looked")
            base.execute("INSERT INTO looked VALUES (?, ?)", (memory.now, min([whole, memory.now, *unseen, *later])))

    @staticmethod
    def _keep(
        base: sqlite3.Connection,
        memory: Memory,
        found: Sorted,
        shown: set[str],
        threads: dict[str, _Thread],
        letters: dict[str, _Letter],
    ) -> None:
        """What another session has written since `memory` was read stays as it is, and is looked at again."""
        thread = found.thread
        there, known = threads.get(thread.id), memory.threads.get(thread.id)
        moved = there != known
        dues = []
        for c in thread.thread:
            state = found.states.get(c.id)
            if state is None or (state == "open" and c.id not in shown):
                continue
            now_there = letters.get(c.id)
            overtaken = moved and state == "open" and now_there and now_there.state != "open"
            if now_there != memory.letters.get(c.id) or overtaken or c.id in found.unproven:
                moved = True
                continue
            due = now_there.due if now_there and state == "later" else ""
            dues += [due] if due else []
            base.execute(
                "INSERT OR REPLACE INTO letter (id, seal, state, due, since, thread, at, read) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (c.id, seal(c), state, due, now_there.since if now_there else "", thread.id, c.at, memory.now),
            )
        ours = max(found.ours, there.ours if there else "")
        base.execute(
            "INSERT OR REPLACE INTO thread (id, replies, state, due, ours, read) VALUES (?, ?, ?, ?, ?, ?)",
            (
                thread.id,
                thread.many_replies,
                "open" if moved else found.state,
                min(dues, default=""),
                ours,
                memory.now,
            ),
        )

    # --- What becomes of a comment -----------------------------------------------------------------------------------

    def put_away(self, comments: Iterable[str], due: datetime | None = None) -> list[str]:
        """These and no others, for good or until `due`. Gives back those that were ever shown: one that nobody has seen
        cannot be put away."""
        state, until = ("later", as_written(due)) if due else ("done", "")
        found = []
        with self._open() as base:
            for own in dict.fromkeys(comments):
                row = base.execute("SELECT at FROM letter WHERE id = ?", (own,)).fetchone()
                if row is None:
                    continue
                found.append(own)
                since = as_written(self.now()) if due else ""
                base.execute("UPDATE letter SET state = ?, due = ?, since = ? WHERE id = ?", (state, until, since, own))
                if due:  # after a long pause, this one still has to come back
                    base.execute("UPDATE looked SET all_shown_before = min(all_shown_before, ?)", row)
                self._look_again(base, own)
        return found

    def needs_no_answer(self, comment: Comment) -> None:
        """One the user has just seen in the window, whether it was shown before or not."""
        with self._open() as base:
            base.execute(
                "INSERT OR REPLACE INTO letter (id, seal, state, due, since, thread, at, read) "
                "VALUES (?, ?, 'done', '', '', ?, ?, ?)",
                (comment.id, seal(comment), thread_of(comment.id), comment.at, as_written(self.now())),
            )
            self._look_again(base, comment.id)

    def _look_again(self, base: sqlite3.Connection, comment: str) -> None:
        """At the whole thread, whatever the number of its answers: there may be one that nobody has seen."""
        base.execute(
            "INSERT INTO thread (id, replies, state, due, ours, read) VALUES (?, -1, 'open', '', '', ?) "
            "ON CONFLICT (id) DO UPDATE SET state = 'open'",
            (thread_of(comment), as_written(self.now())),
        )


def _threads_in(base: sqlite3.Connection) -> dict[str, _Thread]:
    rows = base.execute("SELECT id, replies, state, due, ours, read FROM thread")
    return {own: _Thread(*rest) for own, *rest in rows}


def _letters_in(base: sqlite3.Connection) -> dict[str, _Letter]:
    return {own: _Letter(*rest) for own, *rest in base.execute("SELECT id, seal, state, due, since FROM letter")}
