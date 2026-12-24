"""The ledger: what was asked, what was answered, what was done. Each line carries the hash of the one before.

A line changed, taken out or put in between breaks the chain, and `verify` names the place. That finds accidents and
careless edits. Who can write the file can also compute the chain anew or cut it off: against that, keep the last hash
somewhere else (`night-editor log` prints it).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from filelock import FileLock

from night_editor.errors import NightEditorError

_START = "0" * 64


class LedgerBroken(NightEditorError):
    """The chain does not hold. Nothing more is written to it, and so nothing more is changed."""


@dataclass(frozen=True, slots=True)
class Entry:
    n: int
    at: str
    event: str
    fields: dict[str, Any]
    prev: str
    hash: str


def _digest(n: int, at: str, event: str, fields: dict[str, Any], prev: str) -> str:
    text = json.dumps([n, at, event, fields, prev], ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


class Ledger:
    """One file for all sessions of this user; a lock keeps two of them from writing at once."""

    def __init__(self, path: Path, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self.path = path
        self._now = now
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._lock = FileLock(path.with_suffix(".lock"), timeout=10)

    def __iter__(self) -> Iterator[Entry]:
        """Every entry, checked on the way."""
        if not self.path.exists():
            return
        prev = _START
        with self.path.open(encoding="utf-8") as file:
            for n, line in enumerate(file, start=1):
                try:
                    raw = json.loads(line)
                    entry = Entry(raw["n"], raw["at"], raw["event"], raw["fields"], raw["prev"], raw["hash"])
                    good = (
                        entry.n == n
                        and entry.prev == prev
                        and entry.hash == _digest(n, entry.at, entry.event, entry.fields, prev)
                    )
                except (ValueError, KeyError, TypeError) as error:
                    raise LedgerBroken(f"line {n} of {self.path} cannot be read") from error
                if not good:
                    raise LedgerBroken(f"line {n} of {self.path} does not follow from the one before")
                prev = entry.hash
                yield entry

    def verify(self) -> tuple[int, str]:
        """How many entries there are, and the last one's hash."""
        count, head = 0, _START
        for entry in self:
            count, head = entry.n, entry.hash
        return count, head

    def append(self, event: str, **fields: Any) -> Entry:
        with self._lock:
            count, prev = self.verify()
            n, at = count + 1, self._now().isoformat(timespec="seconds")
            entry = Entry(n, at, event, fields, prev, _digest(n, at, event, fields, prev))
            line = json.dumps(
                {"n": n, "at": at, "event": event, "fields": fields, "prev": prev, "hash": entry.hash},
                ensure_ascii=True,
            )
            with self.path.open("a", encoding="utf-8", newline="\n") as file:
                file.write(line + "\n")
        return entry

    def made(self) -> list[Entry]:
        """The changes that went out and were not refused. One without an end is among them: whoever was switched off
        after sending it does not know what became of it."""
        out: dict[Any, Entry] = {}
        for entry in self:
            if entry.event == "writing":
                out[entry.fields["change"]] = entry
            elif entry.event == "not written":
                out.pop(entry.fields.get("change"), None)
        return list(out.values())

    def is_today(self, entry: Entry) -> bool:
        """By the user's clock."""
        return datetime.fromisoformat(entry.at).astimezone().date() == self._now().astimezone().date()

    def made_today(self) -> int:
        return sum(map(self.is_today, self.made()))

    def count_today(self, event: str) -> int:
        return sum(e.event == event and self.is_today(e) for e in self)

    def happened_today(self, event: str, **fields: Any) -> bool:
        return any(
            e.event == event and all(e.fields.get(k) == v for k, v in fields.items()) and self.is_today(e) for e in self
        )
