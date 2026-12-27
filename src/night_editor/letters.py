"""Letters to the editor: which comments are dealt with, so that nobody is asked about them twice.

A small database on this computer. It has ids, times and what became of each comment, and never a word or a name of what
somebody wrote: those stay at YouTube. No safeguard leans on it. If it is lost, every comment is new again, and every
answer still opens its window.
"""

from __future__ import annotations

import hashlib
import sqlite3
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final, Literal

from night_editor.comment import Comment, bare, thread_of
from night_editor.errors import NightEditorError

# "old": from before a pause so long that nobody knows any more whether it was dealt with.
State = Literal["open", "later", "done", "answered", "old"]

KEPT: Final = timedelta(days=30)  # YouTube's rule: what a program keeps for longer, it has to have looked up again
_VERSION: Final = 1
_BUSY: Final = 10  # seconds, while another session writes
_ORDER: Final[tuple[State, ...]] = ("open", "later", "done", "old", "answered")  # what a thread is, by what is in it
_TABLES: Final = (
    "CREATE TABLE thread (id TEXT PRIMARY KEY, replies INTEGER NOT NULL, state TEXT NOT NULL, due TEXT NOT NULL, "
    "ours TEXT NOT NULL, checked TEXT NOT NULL) WITHOUT ROWID",
    "CREATE TABLE letter (id TEXT PRIMARY KEY, thread TEXT NOT NULL, print TEXT NOT NULL, state TEXT NOT NULL, "
    "due TEXT NOT NULL) WITHOUT ROWID",
    "CREATE INDEX letter_thread ON letter (thread)",
    "CREATE TABLE looked (at TEXT NOT NULL)",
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


@dataclass(frozen=True, slots=True)
class _Letter:
    print: str
    state: State
    due: str


@dataclass(frozen=True, slots=True)
class Sorted:
    """A thread, and what became of each comment in it that is not the channel's own."""

    thread: Comment
    ours: str
    states: dict[str, State]
    new: frozenset[str]  # open, and not shown before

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
    threads: dict[str, _Thread] = field(default_factory=dict)
    letters: dict[str, _Letter] = field(default_factory=dict)
    lost_before: str = ""  # what was dealt with until then had to be forgotten
    found: list[Sorted] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    quiet: Counter[State] = field(default_factory=Counter)

    def is_unchanged(self, thread: Comment, me: str) -> bool:
        """Whether nothing in there needs a look. `thread` came without all its answers, so this goes by their number,
        and by those that did come."""
        known = self.threads.get(thread.id)
        if known is None or known.replies != thread.many_replies or known.state == "open":
            return False
        if known.state == "later" and known.due <= self.now:
            return False
        if any(c.author_id != me and self._known(c) is None for c in thread.thread):
            return False
        self.unchanged.append(thread.id)
        self.quiet[known.state] += 1
        return True

    def sort(self, thread: Comment, me: str) -> Sorted:
        """What is open in a thread that has all its answers with it."""
        ours = max((c.at for c in thread.thread if c.author_id == me), default="")
        theirs = [c for c in thread.thread if c.author_id != me]
        states = {c.id: self._state(c, self.threads.get(thread.id), ours) for c in theirs}
        new = frozenset(c.id for c in theirs if states[c.id] == "open" and self._known(c) is None)
        found = Sorted(thread, ours, states, new)
        self.found.append(found)
        if theirs and found.state != "open":
            self.quiet[found.state] += 1
        return found

    def _known(self, comment: Comment) -> _Letter | None:
        """YouTube lets people rewrite a comment. Then it is another one."""
        letter = self.letters.get(comment.id)
        return letter if letter and letter.print == _print(comment) else None

    def _state(self, comment: Comment, thread: _Thread | None, ours: str) -> State:
        letter = self._known(comment)
        if letter and letter.state in {"answered", "done", "old"}:
            return letter.state
        # Whoever writes in a thread has read what stood there. Only a word newer than the last one we knew says so: a
        # comment YouTube had held back shows up late, behind an answer that was not meant for it.
        if comment.at < ours and (thread is None or thread.ours < ours):
            return "answered"
        if letter and letter.state == "later" and letter.due > self.now:
            return "later"
        if comment.id not in self.letters and comment.at < self.lost_before:
            return "old"
        return "open"


def _print(comment: Comment) -> str:
    """To notice that a comment was rewritten, without keeping what it says."""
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
        self._now = now

    @contextmanager
    def _open(self) -> Iterator[sqlite3.Connection]:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with closing(self._connected()) as base, base:
                base.execute("BEGIN IMMEDIATE")
                (version,) = base.execute("PRAGMA user_version").fetchone()
                if version == 0:
                    for table in _TABLES:
                        base.execute(table)
                elif version != _VERSION:
                    raise LettersError("the memory of comments was written by another version of Night Editor")
                yield base
        except (sqlite3.Error, OSError) as error:
            raise LettersError(f"the memory of comments cannot be used: {error}") from error

    def _connected(self) -> sqlite3.Connection:
        """What is no database, or a damaged one, is put aside. Nothing is lost with it but the memory."""
        try:
            return self._sound()
        except sqlite3.OperationalError:  # busy, or no right to write there: that says nothing about the file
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
            (word,) = base.execute("PRAGMA quick_check(1)").fetchone()
        except sqlite3.Error:
            base.close()  # Windows moves no file that somebody holds
            raise
        if word != "ok":
            base.close()
            raise sqlite3.DatabaseError(word)
        return base

    def recall(self) -> Memory:
        """What is known, but for what was not looked up again for too long."""
        now = self._now()
        memory, too_old = Memory(as_written(now)), as_written(now - KEPT)
        with self._open() as base:
            base.execute("DELETE FROM thread WHERE checked < ?", (too_old,))
            base.execute("DELETE FROM letter WHERE thread NOT IN (SELECT id FROM thread)")
            if self._aside.exists() and self._aside.stat().st_mtime < (now - KEPT).timestamp():
                self._aside.unlink()
            looked = base.execute("SELECT max(at) FROM looked").fetchone()[0] or ""
            memory.lost_before = looked if looked < too_old else ""
            for own, *thread in base.execute("SELECT id, replies, state, due, ours FROM thread"):
                memory.threads[own] = _Thread(*thread)
            for own, *letter in base.execute("SELECT id, print, state, due FROM letter"):
                memory.letters[own] = _Letter(*letter)
        return memory

    def keep(self, memory: Memory, shown: set[str], *, everywhere: bool) -> None:
        """What a look has found. Only the comments that were `shown` count as seen; the rest is new the next time as
        well. `everywhere`: it was at the whole channel, not at one video."""
        with self._open() as base:
            if everywhere:
                base.execute("DELETE FROM looked")
                base.execute("INSERT INTO looked VALUES (?)", (memory.now,))
            still_there = [(memory.now, own) for own in memory.unchanged]
            base.executemany("UPDATE thread SET checked = ? WHERE id = ?", still_there)
            for found in memory.found:
                self._keep(base, memory, found, shown)

    @staticmethod
    def _keep(base: sqlite3.Connection, memory: Memory, found: Sorted, shown: set[str]) -> None:
        thread = found.thread
        letters = [
            {"id": c.id, "thread": thread.id, "print": _print(c), "state": state, "now": memory.now}
            for c in thread.thread
            if (state := found.states.get(c.id)) and (state != "open" or c.id in shown)
        ]
        # Another session may have put one away since we looked. That holds, unless it was rewritten.
        base.executemany(
            "INSERT INTO letter (id, thread, print, state, due) VALUES (:id, :thread, :print, :state, '') "
            "ON CONFLICT (id) DO UPDATE SET print = excluded.print, state = excluded.state, due = '' "
            "WHERE print != excluded.print OR state = 'open' OR (state = 'later' "
            "AND (excluded.state = 'answered' OR (excluded.state = 'open' AND due <= :now)))",
            letters,
        )
        dues = [memory.letters[own].due for own, state in found.states.items() if state == "later"]
        base.execute(
            "INSERT OR REPLACE INTO thread (id, replies, state, due, ours, checked) VALUES (?, ?, ?, ?, ?, ?)",
            (thread.id, thread.many_replies, found.state, min(dues, default=""), found.ours, memory.now),
        )

    def put_away(
        self,
        comments: Iterable[str],
        state: State,
        due: datetime | None = None,
        *,
        also: Comment | None = None,
        ours: str = "",
    ) -> list[str]:
        """The threads these comments are in, as far as they were shown: what was not is still new. `also`: one the user
        has just seen in the window. `ours`: when the answer to it was written. Gives back the threads in which there
        was something to put away."""
        until, now = as_written(due) if due else "", as_written(self._now())
        found = []
        with self._open() as base:
            for thread in dict.fromkeys(map(thread_of, comments)):
                changed = base.execute(
                    "UPDATE letter SET state = ?, due = ? WHERE thread = ? AND state IN ('open', 'later', 'old')",
                    (state, until, thread),
                ).rowcount
                if also and thread_of(also.id) == thread:
                    base.execute(
                        "INSERT OR REPLACE INTO letter (id, thread, print, state, due) VALUES (?, ?, ?, ?, ?)",
                        (also.id, thread, _print(also), state, until),
                    )
                    changed += 1
                if changed:
                    found.append(thread)
                    # Its answers are read again next time, whatever their number: there may be one nobody has seen.
                    base.execute(
                        "INSERT INTO thread (id, replies, state, due, ours, checked) VALUES (?, -1, 'open', '', ?, ?) "
                        "ON CONFLICT (id) DO UPDATE SET state = 'open', ours = max(ours, excluded.ours)",
                        (thread, ours, now),
                    )
        return found

    def forget(self) -> bool:
        """All of it."""
        try:
            was_there = self.path.exists()
            for path in (self.path, self._journal, self._aside):
                path.unlink(missing_ok=True)
        except OSError as error:
            raise LettersError(f"{self.path} cannot be deleted: {error}") from error
        return was_there
