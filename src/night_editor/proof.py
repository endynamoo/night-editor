"""The proof: what lies on the editor's desk. What is on it is what goes out, and nothing else does."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any, Final

from night_editor.text import hidden_characters, is_odd, links

LINK_SHOWN: Final = 110


@dataclass(frozen=True, slots=True)
class Change:
    """One field, as it is and as it would be."""

    field: str
    before: str
    after: str


def _short(link: str) -> str:
    """A link's name stands at its beginning, so a long one is cut at the end."""
    return link if len(link) <= LINK_SHOWN else f"{link[:LINK_SHOWN]}\u2026 ({len(link)} characters)"


@dataclass(frozen=True, slots=True)
class Proof:
    """A change to one thing on the channel, ready to be looked at."""

    question: str
    target: str
    url: str
    changes: tuple[Change, ...]
    reason: str = ""

    @property
    def fingerprint(self) -> str:
        """The same for the same proof only: the answer has to name it."""
        text = json.dumps(asdict(self), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()

    @property
    def alarms(self) -> tuple[str, ...]:
        """What can deceive. All of these are always shown."""
        said: list[str] = []
        for c in self.changes:
            name = c.field.lower()
            hidden = hidden_characters(c.after) - hidden_characters(c.before)
            if hidden > 0:
                many = "1 character" if hidden == 1 else f"{hidden} characters"
                said.append(f"{many} in the new {name} that nobody can see: look for \u27e8 \u27e9")
            if c.before.strip() and not c.after.strip():
                said.append(f"The {name} would be empty")
            if odd := [link for link in links(c.after) if link not in links(c.before) and is_odd(link)]:
                more = f", and {len(odd) - 1} more like it" if len(odd) > 1 else ""
                said.append(f"A new link in the {name} whose name can deceive: {_short(odd[0])}{more}")
            if c.field == "Tags" and sorted(c.before.split("\n")) == sorted(c.after.split("\n")):
                said.append("The same tags in another order")
        return tuple(said)

    @property
    def notes(self) -> tuple[str, ...]:
        """What is easy to overlook in a long text."""
        said: list[str] = []
        for c in self.changes:
            old, new, name = links(c.before), links(c.after), c.field.lower()
            said += [f"New link in the {name}: {_short(link)}" for link in new if link not in old and not is_odd(link)]
            said += [f"Link gone from the {name}: {_short(link)}" for link in old if link not in new]
        return tuple(said)

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=True)

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> Proof:
        return cls(
            question=str(data["question"]),
            target=str(data["target"]),
            url=str(data["url"]),
            changes=tuple(Change(str(c["field"]), str(c["before"]), str(c["after"])) for c in data["changes"]),
            reason=str(data["reason"]),
        )
