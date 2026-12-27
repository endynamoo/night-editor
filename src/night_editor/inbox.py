"""One look at the comments: what nobody has dealt with yet, wherever it stands."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Final

from night_editor.comment import Comment
from night_editor.letters import Letters, LettersError, Memory, Sent, Sorted, State, as_written
from night_editor.youtube import YouTube

FETCHED_MOST: Final = 100  # threads whose answers are fetched one by one in a single look
_TIME_TO: Final = 2  # what `urgency` gives to a thread in which nothing seems to have changed


@dataclass(frozen=True, slots=True)
class Look:
    found: list[Sorted]
    memory: Memory
    trouble: str = ""  # why there was no memory to go by
    quiet: Counter[State] = field(default_factory=Counter)  # threads that are not shown, by what became of them
    unread: int = 0  # threads with something new or open that have to wait for the next look
    cut_off: bool = False  # there are more threads than are looked through
    whole: str | None = None  # see `Letters.keep`

    @property
    def open(self) -> list[Sorted]:
        """Whoever wrote last comes first."""
        return sorted((s for s in self.found if s.open), key=lambda s: s.open[-1].at, reverse=True)


class Inbox:
    def __init__(self, youtube: YouTube, letters: Letters, sent: Callable[[], list[Sent]]) -> None:
        """`sent`: what the log knows of the answers that went out through here."""
        self._youtube = youtube
        self._letters = letters
        self._sent = sent

    def _recall(self) -> tuple[Memory, str]:
        try:
            memory, trouble = self._letters.recall(), ""
        except LettersError as error:
            memory, trouble = Memory(as_written(self._letters.now())), str(error)
        memory.sent = self._sent()
        return memory, trouble

    def waiting(self, video_id: str | None) -> Look:
        """All threads, so that a question somebody adds to an old one is not missed."""
        me, began = self._youtube.own.id, as_written(self._letters.now())
        threads, cut_off = self._youtube.all_threads(video_id)
        memory, _ = self._recall()
        whole, quiet, wanted = [], [], []
        for thread in threads:
            if len(thread.replies) >= thread.many_replies:
                whole.append(thread)
            elif (urgency := memory.urgency(thread, me)) is None:
                quiet.append(thread)
            else:
                known = memory.threads.get(thread.id)
                wanted.append((urgency, known.read if known else "", thread))
        wanted.sort(key=lambda w: w[:2])  # of the same urgency, the one that has waited longest
        unread: list[Comment] = []
        for i, (urgency, _, thread) in enumerate(wanted):
            if i < FETCHED_MOST or (urgency == _TIME_TO and memory.is_overdue(thread)):
                whole.append(self._youtube.with_all_answers(thread))
            else:
                (quiet if urgency == _TIME_TO else unread).append(thread)

        # Another session may have sent an answer in the meantime, and it is among what was just read. It stands in the
        # log since before it went out, so it is known now.
        memory, trouble = self._recall()
        found = [memory.sort(thread, me) for thread in whole]
        whole_until: str | None = "" if cut_off else min([began, *(t.at for t in unread)])
        if video_id or (unread and memory.lost_before):  # after a long pause, the mark stays until all is read
            whole_until = None
        states = [memory.threads[t.id].state for t in quiet if t.id in memory.threads]
        states += [s.state for s in found if s.states and not s.open]
        return Look(
            found=found,
            memory=memory,
            trouble=trouble,
            quiet=Counter(states),
            unread=len(unread),
            cut_off=cut_off,
            whole=whole_until,
        )

    def newest(self, video_id: str | None, many: int) -> Look:
        """The newest threads, whatever became of them."""
        threads, me = self._youtube.comments(video_id, many), self._youtube.own.id
        memory, trouble = self._recall()
        return Look([memory.sort(thread, me) for thread in threads], memory, trouble)

    def was_shown(self, look: Look, comments: set[str]) -> str:
        """To be called with what really went out. Gives back why it could not be remembered, if so."""
        if look.trouble:
            return look.trouble
        try:
            self._letters.keep(look.memory, look.found, comments, look.whole)
        except LettersError as error:
            return str(error)
        return ""
