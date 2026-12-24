"""The proof: what lies on the editor's desk. What is on it is what goes out, and nothing else does."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any, Final

from night_editor.text import hidden_in, is_odd, links, name_ends, reveal

LINK_SHOWN: Final = 110
ODD_SHOWN: Final = 3


@dataclass(frozen=True, slots=True)
class Change:
    """One field, as it is and as it would be."""

    field: str
    before: str
    after: str


@dataclass(frozen=True, slots=True)
class Picture:
    """A video's picture, as it is and as it would be: in base64 the very bytes that are kept and sent."""

    before: str
    after: str
    about_before: str
    about_after: str
    remark: str = ""


@dataclass(frozen=True, slots=True)
class Moving:
    """A video file on this computer that the window can show."""

    file: str
    sha256: str
    width: int
    height: int
    seconds: int


@dataclass(frozen=True, slots=True)
class NewVideo:
    """A file that would become a video. Then the changes have nothing before them."""

    about: str
    settings: str
    remark: str = ""


def _short(link: str) -> str:
    """A link as it really is, cut behind its name. A name that is too long itself is cut in the middle: whose it is
    stands at its end."""
    name, rest = reveal(link[: name_ends(link)]), reveal(link[name_ends(link) :])
    if len(name) + len(rest) <= LINK_SHOWN:
        return name + rest
    if len(name) > LINK_SHOWN:
        name = f"{name[:40]}\u2026{name[-60:]}"
    return f"{name}{rest[: LINK_SHOWN - len(name)]}\u2026 ({len(link)} characters)"


def _only_in_the_first(one: str, other: str) -> list[str]:
    """Links, the ones with an "https://" first: "a.txt" is hardly one, and there is not room for all."""
    there = set(links(other))
    return sorted((link for link in links(one) if link not in there), key=lambda link: "://" not in link)


@dataclass(frozen=True, slots=True)
class Proof:
    """A change to one thing on the channel, ready to be looked at."""

    question: str
    target: str
    url: str
    changes: tuple[Change, ...] = ()
    reason: str = ""
    pictures: tuple[Picture, ...] = ()
    video: NewVideo | None = None
    still: str = ""  # the picture of the video it is about, in base64
    moving: Moving | None = None  # or the video itself
    words: str = ""  # what it says there now, where that is not what changes
    answers: str = ""  # the comment that is answered

    @property
    def fingerprint(self) -> str:
        """The same for the same proof only: the answer has to name it."""
        text = json.dumps(asdict(self), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()

    @property
    def alarms(self) -> tuple[str, ...]:
        """What can deceive. All of these are always shown."""
        said: list[str] = []
        if hidden_in(self.answers):
            said.append("In the comment stands something nobody can see: look for \u27e8 \u27e9")
        for c in self.changes:
            name = c.field.lower()
            hidden = (hidden_in(c.after) - hidden_in(c.before)).total()  # one exchanged for another is a new one
            if hidden > 0:
                many = "1 character" if hidden == 1 else f"{hidden} characters"
                said.append(f"{many} in the new {name} that nobody can see: look for \u27e8 \u27e9")
            if c.before.strip() and not c.after.strip():
                said.append(f"The {name} would be empty")
            odd = [link for link in _only_in_the_first(c.after, c.before) if is_odd(link)]
            said += [f"A new link in the {name} whose name can deceive: {_short(link)}" for link in odd[:ODD_SHOWN]]
            if len(odd) > ODD_SHOWN:
                said.append(f"And {len(odd) - ODD_SHOWN} more new links like that")
            if c.field == "Visibility" and "public" in c.after and not c.before.startswith("public:"):
                said.append("Everyone will be able to see this video, and YouTube may tell your subscribers")
            if c.field == "Tags":
                old, new = c.before.split("\n"), c.after.split("\n")
                stay, stayed = [t for t in old if t in new], [t for t in new if t in old]
                if stay != stayed:
                    same = sorted(stay) == sorted(stayed)
                    said.append("The tags that stay are in another order" if same else "A tag is there less often")
        return tuple(said)

    @property
    def notes(self) -> tuple[str, ...]:
        """What is easy to overlook in a long text. The new ones first: a window may not have room for all."""
        new, gone = [], []
        for c in self.changes:
            name = c.field.lower()
            fresh = (link for link in _only_in_the_first(c.after, c.before) if not is_odd(link))
            new += [f"New link in the {name}: {_short(link)}" for link in fresh]
            gone += [f"Link gone from the {name}: {_short(link)}" for link in _only_in_the_first(c.before, c.after)]
        remarks = [p.remark for p in self.pictures] + ([self.video.remark] if self.video else [])
        return (*filter(None, remarks), *new, *gone)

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
            pictures=tuple(Picture(**{str(k): str(v) for k, v in p.items()}) for p in data.get("pictures", ())),
            still=str(data.get("still", "")),
            words=str(data.get("words", "")),
            answers=str(data.get("answers", "")),
            moving=Moving(str(m["file"]), str(m["sha256"]), int(m["width"]), int(m["height"]), int(m["seconds"]))
            if (m := data.get("moving"))
            else None,
            video=NewVideo(**{str(k): str(v) for k, v in film.items()}) if (film := data.get("video")) else None,
        )
