"""The proof: what lies on the editor's desk. What is on it is what goes out, and nothing else does."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any

from night_editor.text import hidden_characters, is_odd, links


@dataclass(frozen=True, slots=True)
class Change:
    """One field, as it is and as it would be."""

    field: str
    before: str
    after: str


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
    def warnings(self) -> tuple[str, ...]:
        """What is easy to overlook in a long text."""
        said: list[str] = []
        for c in self.changes:
            old, new = links(c.before), links(c.after)
            for link in new:
                if link not in old:
                    odd = ". Its name uses unusual letters: look twice" if is_odd(link) else ""
                    said.append(f"New link in the {c.field.lower()}: {link}{odd}")
            said += [f"Link gone from the {c.field.lower()}: {link}" for link in old if link not in new]
            hidden = hidden_characters(c.after) - hidden_characters(c.before)
            if hidden > 0:
                where = f"the new {c.field.lower()}"
                many = "1 character" if hidden == 1 else f"{hidden} characters"
                said.append(f"{many} in {where} that nobody can see: look for \u27e8 \u27e9")
            if c.before.strip() and not c.after.strip():
                said.append(f"The {c.field.lower()} would be empty")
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
