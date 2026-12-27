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
SHOWS_LATE: Final = timedelta(days=1)  # YouTube may take a while to list an answer; until then we take our word for it
_VERSION: Final = 1
_BUSY: Final = 10  # seconds, while another session writes
_ORDER: Final[tuple[State, ...]] = ("open", "later", "done", "old", "answered")  # what a thread is, by what is in it
_TABLES: Final = (
    "CREATE TABLE thread (id TEXT PRIMARY KEY, replies INTEGER NOT NULL, state TEXT NOT NULL, due TEXT NOT NULL, "
    "by_hand TEXT NOT NULL, read TEXT NOT NULL) WITHOUT ROWID",
    "CREATE TABLE letter (id TEXT PRIMARY KEY, seal TEXT NOT NULL, state TEXT NOT NULL, due TEXT NOT NULL, "
    "thread TEXT NOT NULL, at TEXT NOT NULL) WITHOUT ROWID",
    "CREATE TABLE sent (letter TEXT NOT NULL, words TEXT NOT NULL, seal TEXT NOT NULL, at TEXT NOT NULL, "
    "comment TEXT NOT NULL, thread TEXT NOT NULL, PRIMARY KEY (letter, words)) WITHOUT ROWID",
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
    by_hand: str  # when the channel's last word in it was written that did not go through here
    read: str  # when all of it was read


@dataclass(frozen=True, slots=True)
class _Letter:
    seal: str
    state: State
    due: str


@dataclass(frozen=True, slots=True)
class _Sent:
    """An answer that went through here, noted before it went. It settles the one comment that stood in the window."""

    letter: str
    words: str
    seal: str
    at: str
    comment: str  # its own id, once it is known

    def is_that(self, comment: Comment) -> bool:
        return comment.id == self.comment if self.comment else _hash(bare(comment.text)) == self.words


@dataclass(frozen=True, slots=True)
class Sorted:
    """A thread, and what became of each comment in it that is not the channel's own."""

    thread: Comment
    by_hand: str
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
    stale: str = ""  # what was read before this has to be read again
    just_sent: str = ""
    threads: dict[str, _Thread] = field(default_factory=dict)
    letters: dict[str, _Letter] = field(default_factory=dict)
    sent: dict[str, list[_Sent]] = field(default_factory=dict)  # by thread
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

    def sort(self, thread: Comment, me: str) -> Sorted:
        """What is open in a thread that has all its answers with it."""
        ours = [c for c in thread.thread if c.author_id == me]
        theirs = [c for c in thread.thread if c.author_id != me]
        sent = self.sent.get(thread.id, [])
        by_hand = max((c.at for c in ours if not any(s.is_that(c) for s in sent)), default="")
        settled = {(s.letter, s.seal) for s in sent if s.at > self.just_sent or any(map(s.is_that, ours))}
        last = max((c.at for c in ours), default="")
        states = {c.id: self._state(c, self.threads.get(thread.id), by_hand, last, settled) for c in theirs}
        new = frozenset(c.id for c in theirs if states[c.id] == "open" and self._known(c) is None)
        return Sorted(thread, by_hand, states, new)

    def _known(self, comment: Comment) -> _Letter | None:
        """YouTube lets people rewrite a comment. Then it is another one."""
        letter = self.letters.get(comment.id)
        return letter if letter and letter.seal == seal(comment) else None

    def _state(
        self, comment: Comment, thread: _Thread | None, by_hand: str, last: str, settled: set[tuple[str, str]]
    ) -> State:
        letter = self._known(comment)
        there_still = last >= comment.at  # unless the user has deleted their answer
        if letter and (letter.state in {"done", "old"} or (letter.state == "answered" and there_still)):
            return letter.state
        # Whoever writes in a thread has read what stood there. Only a word newer than the last one we knew says so: a
        # comment YouTube had held back shows up late, behind an answer that was not meant for it.
        read = comment.edited < by_hand and (thread is None or thread.by_hand < by_hand)
        if read or (comment.id, seal(comment)) in settled:
            return "answered"
        if letter and letter.state == "later" and letter.due > self.now:
            return "later"
        if comment.id not in self.letters and comment.edited < self.lost_before:
            return "old"
        return "open"


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[:16]


def seal(comment: Comment) -> str:
    """This comment in this wording: to notice that it was rewritten, without keeping what it says."""
    return _hash(f"{comment.id}\n{comment.picture}\n{bare(comment.text)}")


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
        memory = Memory(as_written(now), as_written(now - STALE), as_written(now - SHOWS_LATE))
        with self._open() as base:
            base.execute("DELETE FROM thread WHERE read < ?", (too_old,))
            for table in ("letter", "sent"):
                base.execute(f"DELETE FROM {table} WHERE thread NOT IN (SELECT id FROM thread)")  # noqa: S608
            if self._aside.is_file() and self._aside.stat().st_mtime < (now - KEPT).timestamp():
                self._aside.unlink()
            for at, all_shown_before in base.execute("SELECT at, all_shown_before FROM looked"):
                memory.lost_before = all_shown_before if at < too_old else ""
            memory.threads, memory.letters = _threads_in(base), _letters_in(base)
            for thread, *sent in base.execute("SELECT thread, letter, words, seal, at, comment FROM sent"):
                memory.sent.setdefault(thread, []).append(_Sent(*sent))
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
            if letters.get(c.id) != memory.letters.get(c.id):
                moved = True
                continue
            due = memory.letters[c.id].due if state == "later" else ""
            dues += [due] if due else []
            base.execute(
                "INSERT OR REPLACE INTO letter (id, seal, state, due, thread, at) VALUES (?, ?, ?, ?, ?, ?)",
                (c.id, seal(c), state, due, thread.id, c.at),
            )
        by_hand = max(found.by_hand, there.by_hand if there else "")
        base.execute(
            "INSERT OR REPLACE INTO thread (id, replies, state, due, by_hand, read) VALUES (?, ?, ?, ?, ?, ?)",
            (
                thread.id,
                thread.many_replies,
                "open" if moved else found.state,
                min(dues, default=""),
                by_hand,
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
                base.execute("UPDATE letter SET state = ?, due = ? WHERE id = ?", (state, until, own))
                if due:  # after a long pause, this one still has to come back
                    base.execute("UPDATE looked SET all_shown_before = min(all_shown_before, ?)", row)
                self._look_again(base, own)
        return found

    def needs_no_answer(self, comment: Comment) -> None:
        """One the user has just seen in the window, whether it was shown before or not."""
        with self._open() as base:
            self._settle(base, comment, "done")

    def sending(self, comment: Comment, words: str) -> None:
        """Before an answer to it goes out. Whatever becomes of that, and whoever looks meanwhile: it is not taken for
        one that was written by hand, by somebody who has read the whole thread."""
        with self._open() as base:
            self._look_again(base, comment.id)
            base.execute(
                "INSERT OR REPLACE INTO sent (letter, words, seal, at, comment, thread) VALUES (?, ?, ?, ?, '', ?)",
                (comment.id, _hash(bare(words)), seal(comment), as_written(self.now()), thread_of(comment.id)),
            )

    def not_sent(self, comment: Comment, words: str) -> None:
        with self._open() as base:
            base.execute("DELETE FROM sent WHERE letter = ? AND words = ?", (comment.id, _hash(bare(words))))

    def was_sent(self, comment: Comment, words: str, own: str) -> None:
        """`own`: the id of the answer."""
        with self._open() as base:
            which = (own, comment.id, _hash(bare(words)))
            base.execute("UPDATE sent SET comment = ? WHERE letter = ? AND words = ?", which)
            self._settle(base, comment, "answered")

    def _settle(self, base: sqlite3.Connection, comment: Comment, state: State) -> None:
        base.execute(
            "INSERT OR REPLACE INTO letter (id, seal, state, due, thread, at) VALUES (?, ?, ?, '', ?, ?)",
            (comment.id, seal(comment), state, thread_of(comment.id), comment.at),
        )
        self._look_again(base, comment.id)

    def _look_again(self, base: sqlite3.Connection, comment: str) -> None:
        """At the whole thread, whatever the number of its answers: there may be one that nobody has seen."""
        base.execute(
            "INSERT INTO thread (id, replies, state, due, by_hand, read) VALUES (?, -1, 'open', '', '', ?) "
            "ON CONFLICT (id) DO UPDATE SET state = 'open'",
            (thread_of(comment), as_written(self.now())),
        )


def _threads_in(base: sqlite3.Connection) -> dict[str, _Thread]:
    rows = base.execute("SELECT id, replies, state, due, by_hand, read FROM thread")
    return {own: _Thread(*rest) for own, *rest in rows}


def _letters_in(base: sqlite3.Connection) -> dict[str, _Letter]:
    return {own: _Letter(*rest) for own, *rest in base.execute("SELECT id, seal, state, due FROM letter")}
