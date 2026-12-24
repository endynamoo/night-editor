"""What a person must be able to see in a text before they say yes to it."""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

_ZWJ = "\u200d"
# With a scheme, or a bare name: a site may make a link of `example.com/x` too. Better one warning too many: "a.txt" is
# one as well, a number like 0.4.0 is not.
_LINK = re.compile(
    r"""(?:[a-z][a-z0-9+.-]*://[^\s<>"']+|(?<![\w@.-])(?:[\w-]+\.)+[^\W\d_][\w-]+(?::\d+)?(?:[/?\#][^\s<>"']*)?)""",
    re.IGNORECASE,
)
_HOST = re.compile(r"^(?:[a-z][a-z0-9+.-]*://)?(?:[^/?#@]*@)?([^/?#:]+)", re.IGNORECASE)
_AFTER_A_LINK = ".,;:!?)]}\u2026"
_WORD = re.compile(r"\s+|\w+|[^\w\s]")
_ALIKE = 0.35  # less than this in common, and two lines are not two states of one

# Control, format, private, unassigned, and the two separators no editor shows.
_UNSEEN = {"Cc", "Cf", "Co", "Cn", "Cs", "Zl", "Zp"}


def _joins_an_emoji(text: str, i: int) -> bool:
    """Whether the character at `i` is a joiner between two faces."""
    if text[i] != _ZWJ or not 0 < i < len(text) - 1:
        return False
    return all(unicodedata.category(c) in {"So", "Sk"} or c == "\ufe0f" for c in (text[i - 1], text[i + 1]))


def reveal(text: str) -> str:
    """The text with every character nobody can see written out, as ``⟨U+202E⟩``.

    Hidden characters can turn the reading direction round, or carry words that only a machine reads. A
    joiner inside an emoji is the one that is left alone: it is what makes a family out of three faces.
    """
    out: list[str] = []
    for i, char in enumerate(text):
        unseen = unicodedata.category(char) in _UNSEEN or (char.isspace() and char != " ")
        shown = not unseen or char in "\n\t" or _joins_an_emoji(text, i)
        out.append(char if shown else f"\u27e8U+{ord(char):04X}\u27e9")
    return "".join(out)


def hidden_characters(text: str) -> int:
    """How many characters `reveal` has to write out."""
    return reveal(text).count("\u27e8U+") - text.count("\u27e8U+")


def links(text: str) -> tuple[str, ...]:
    """The links in a text, each once, in their order."""
    found = (m.group(0).rstrip(_AFTER_A_LINK) for m in _LINK.finditer(text))
    return tuple(dict.fromkeys(found))


def is_odd(link: str) -> bool:
    """Whether a link's name can be taken for another: letters that are not plain Latin, their coded form, or a name in
    front of an @, where the real one comes only after it."""
    host = _HOST.match(link)
    name = host.group(1).lower() if host else link
    authority = link.split("://", 1)[-1].split("/", 1)[0]
    return not name.isascii() or "xn--" in name or "@" in authority


@dataclass(frozen=True, slots=True)
class Row:
    """One line of a side-by-side view. `None`: there is no line on that side."""

    kind: Literal["same", "changed", "removed", "added"]
    before: str | None
    after: str | None


def side_by_side(before: str, after: str) -> tuple[Row, ...]:
    """Both texts, line by line, with equal lines beside each other."""
    old, new = before.split("\n"), after.split("\n")
    rows: list[Row] = []
    for tag, a0, a1, b0, b1 in difflib.SequenceMatcher(a=old, b=new, autojunk=False).get_opcodes():
        if tag == "equal":
            rows += [Row("same", line, line) for line in old[a0:a1]]
            continue
        left, right = old[a0:a1], new[b0:b1]
        for i in range(max(len(left), len(right))):
            x = left[i] if i < len(left) else None
            y = right[i] if i < len(right) else None
            rows.append(
                Row("changed" if x is not None and y is not None else "removed" if y is None else "added", x, y)
            )
    return tuple(rows)


@dataclass(frozen=True, slots=True)
class Span:
    """A piece of a line, and whether it is one that changed."""

    text: str
    changed: bool


def by_words(before: str, after: str) -> tuple[tuple[Span, ...], tuple[Span, ...]]:
    """Two states of one line, with only the words marked that are not in both."""
    old, new = _WORD.findall(before), _WORD.findall(after)
    match = difflib.SequenceMatcher(a=old, b=new, autojunk=False)
    if match.ratio() < _ALIKE:
        return (Span(before, True),), (Span(after, True),)
    left: list[Span] = []
    right: list[Span] = []
    for tag, a0, a1, b0, b1 in match.get_opcodes():
        if a0 < a1:
            left.append(Span("".join(old[a0:a1]), tag != "equal"))
        if b0 < b1:
            right.append(Span("".join(new[b0:b1]), tag != "equal"))
    return tuple(left), tuple(right)


@dataclass(frozen=True, slots=True)
class Fold:
    """Lines that are the same on both sides and are not shown at first."""

    rows: tuple[Row, ...]


def folded(rows: tuple[Row, ...], around: int = 2, least: int = 4) -> tuple[Row | Fold, ...]:
    """Long stretches where nothing changes, folded, with `around` lines left standing at each change."""
    out: list[Row | Fold] = []
    i = 0
    while i < len(rows):
        end = i
        while end < len(rows) and rows[end].kind == "same":
            end += 1
        if end == i:
            out.append(rows[i])
            i += 1
            continue
        head = 0 if i == 0 else around
        tail = 0 if end == len(rows) else around
        if end - i - head - tail >= least:
            out += [*rows[i : i + head], Fold(rows[i + head : end - tail]), *rows[end - tail : end]]
        else:
            out += rows[i:end]
        i = end
    return tuple(out)
