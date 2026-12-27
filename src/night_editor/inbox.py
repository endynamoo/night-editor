"""One look at the comments: what nobody has dealt with yet, wherever it stands."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from night_editor.letters import Letters, LettersError, Memory, Sorted, State, as_written
from night_editor.youtube import YouTube

FETCHED_MOST: Final = 100  # threads whose answers are fetched one by one in a single look


@dataclass(frozen=True, slots=True)
class Look:
    found: list[Sorted]
    quiet: Counter[State]  # threads that are not shown, by what became of them
    unread: int  # threads with new answers that had to wait for the next look
    memory: Memory
    everywhere: bool
    trouble: str = ""  # why there was no memory to go by


class Inbox:
    def __init__(self, youtube: YouTube, letters: Letters) -> None:
        self._youtube = youtube
        self._letters = letters

    def _recall(self) -> tuple[Memory, str]:
        try:
            return self._letters.recall(), ""
        except LettersError as error:
            return Memory(as_written(datetime.now(UTC))), str(error)

    def waiting(self, video_id: str | None) -> Look:
        """All threads, so that a question somebody adds to an old one is not missed. Whoever wrote last comes first."""
        (memory, trouble), me = self._recall(), self._youtube.own.id
        fetched = unread = 0
        for thread in self._youtube.every_thread(video_id):
            whole = thread
            if len(thread.replies) < thread.many_replies:
                if memory.is_unchanged(thread, me):
                    continue
                if fetched == FETCHED_MOST:
                    unread += 1
                    continue
                fetched += 1
                whole = self._youtube.with_all_answers(thread)
            memory.sort(whole, me)
        found = sorted((s for s in memory.found if s.open), key=lambda s: s.open[-1].at, reverse=True)
        return Look(found, memory.quiet, unread, memory, video_id is None, trouble)

    def newest(self, video_id: str | None, many: int) -> Look:
        """The newest threads, whatever became of them."""
        (memory, trouble), me = self._recall(), self._youtube.own.id
        found = [memory.sort(thread, me) for thread in self._youtube.comments(video_id, many)]
        return Look(found, Counter(), 0, memory, False, trouble)

    def was_shown(self, look: Look, comments: set[str]) -> str:
        """To be called with what really went out. Gives back why it could not be remembered, if so."""
        if look.trouble:
            return look.trouble
        try:
            self._letters.keep(look.memory, comments, everywhere=look.everywhere)
        except LettersError as error:
            return str(error)
        return ""
