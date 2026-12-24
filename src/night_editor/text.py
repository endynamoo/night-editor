"""What a person must be able to see in a text before they say yes to it."""

from __future__ import annotations

import difflib
import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import groupby
from typing import Final, Literal

# --- Characters nobody can see --------------------------------------------------------------------------------------

_ZWJ: Final = "\u200d"
_EMOJI_LOOK: Final = "\ufe0f"
_KEYCAP: Final = "\u20e3"
_BRACKET: Final = "\u27e8"  # what we write them out with, so a real one is written out too

# Control, format, private, unassigned, and the two separators no editor shows ...
_UNSEEN: Final = {"Cc", "Cf", "Co", "Cn", "Cs", "Zl", "Zp"}
# ... and those that count as marks, letters or signs and are drawn as nothing, by all fonts or by common ones: fillers,
# blanks, pieces of tall brackets, and the variation selectors, in which whole sentences can be hidden. A list like this
# is never complete: what is drawn is up to the font.
_BLANK: Final = {
    *(
        0x034F,
        0x115F,
        0x1160,
        0x17B4,
        0x17B5,
        0x180B,
        0x180C,
        0x180D,
        0x180F,
        0x20E8,
        0x2800,
        0x303F,
        0x3164,
        0xFFA0,
        0xFFFC,
    ),
    *(0x13441, 0x13442, 0x16FE4, 0x1D159),
    *(*range(0x1CD0, 0x1D00), *range(0x239B, 0x23B2), *range(0xFE00, 0xFE10), *range(0xE0100, 0xE01F0)),
}
_MARKS_MOST: Final = 4  # on one letter; no living script needs more
_EMPTY_LINES: Final = re.compile(r"\n(?:[^\S\n]*\n){3,}")
_GAP: Final = re.compile(r"[ \u3000]{4,}")  # the second one is the space of Japanese and Chinese, as wide as a letter


# Emoji that Unicode does not count among the "other symbols": info, exclamation marks, a wave, arrows, squares.
_MORE_EMOJI: Final = "\u2139\u203c\u2049\u3030\u2194\u2934\u2935\u25fb\u25fc\u25fd\u25fe"


def _can_be_an_emoji(char: str) -> bool:
    return unicodedata.category(char) == "So" or char in _MORE_EMOJI


def _belongs_to_an_emoji(text: str, i: int) -> bool:
    """A joiner between two faces, or the mark that makes a symbol an emoji: what a keyboard puts in by itself."""
    before, after = text[i - 1 : i], text[i + 1 : i + 2]
    if text[i] == _EMOJI_LOOK:
        return bool(before) and (_can_be_an_emoji(before) or (before in "0123456789#*" and after == _KEYCAP))
    if text[i] == _ZWJ and before and after:
        return (
            _can_be_an_emoji(before) or before == _EMOJI_LOOK or unicodedata.category(before) == "Sk"
        ) and _can_be_an_emoji(after)
    return False


def _script(char: str) -> str:
    """The first word of a character's name: THAI, ARABIC, LATIN ... and COMBINING for marks that go on any letter."""
    return unicodedata.name(char, "").split(" ")[0] if char else ""


def _hidden(text: str) -> list[bool]:
    """For each character, whether nobody can see it where it stands.

    A mark is seen on a letter of its own script, once. The same one again lies exactly on top of the first, and a pile
    of them looks like one: whoever is out of place, and all above it, count as hidden.
    """
    said: list[bool] = []
    base, pile = "", set[str]()
    lost = False
    for i, char in enumerate(text):
        kind = unicodedata.category(char)
        if _belongs_to_an_emoji(text, i):
            hidden = False
        else:
            hidden = kind in _UNSEEN and char != "\n"
            hidden = hidden or (char.isspace() and char not in "\n \u3000") or ord(char) in _BLANK
        if kind.startswith("M"):
            out_of_place = char in pile or len(pile) >= _MARKS_MOST or _script(char) not in {"COMBINING", _script(base)}
            hidden = lost = lost or hidden or (out_of_place and char != _EMOJI_LOOK)
            pile.add(char)
        else:
            base, lost = char, False
            pile.clear()
        said.append(hidden)
    return said


def hidden_in(text: str) -> Counter[str]:
    """Which characters nobody can see, and how many of each."""
    return Counter(char for char, hidden in zip(text, _hidden(text), strict=True) if hidden)


def hidden_characters(text: str) -> int:
    return hidden_in(text).total()


def _count_gap(found: re.Match[str]) -> str:
    said = ""
    for char, run in groupby(found.group()):
        n = len(list(run))
        said += f"\u27e8{n} {'' if char == ' ' else 'wide '}space{'' if n == 1 else 's'}\u27e9"
    return said


def without_gaps(text: str) -> str:
    """Many empty lines as one line that says so: what stands below them should not be out of sight."""
    return _EMPTY_LINES.sub(lambda m: f"\n{_BRACKET}{m[0].count(chr(10)) - 1} empty lines\u27e9\n", text)


def reveal(text: str) -> str:
    """The text with everything written out that we know nobody can see, as ``⟨U+202E⟩`` or ``⟨40 spaces⟩``.

    Hidden characters can turn the reading direction round, or carry words that only a machine reads. What is written
    out can never be taken for what is there: that is why the bracket itself is written out as well.
    """
    shown = "".join(
        f"\u27e8U+{ord(c):04X}\u27e9" if hidden or c == _BRACKET else c
        for c, hidden in zip(text, _hidden(text), strict=True)
    )
    return _GAP.sub(_count_gap, shown)


# --- Links ----------------------------------------------------------------------------------------------------------

_DOT: Final = r"[.\u3002\uff0e\uff61]"  # the dots of East Asia count as one in a web address
_SCHEME: Final = r"[a-z][a-z0-9+.\-]{0,20}://"
_REST: Final = rf"(?:(?!{_SCHEME})[^\s<>])"  # where the next one begins, this one ends: "https://a,https://b" are two
_LINK: Final = re.compile(
    rf"""(?:{_SCHEME}{_REST}+
    |[\w.+-]{{1,64}}@(?:[\w-]+{_DOT})+[^\W\d_][\w-]+     # an e-mail address
    |(?<!\w)@[\w.\-]{{3,}}                               # a channel's @name
    |(?<![\w@-])(?:\d{{1,3}}\.){{3}}\d{{1,3}}(?::\d+)?(?:[/?\#]{_REST}*)?   # numbers only
    |(?<![\w@-])(?:[\w-]+{_DOT})+[^\W\d_][\w-]+(?::\d+)?(?:[/?\#]{_REST}*)?   # a bare name, with or without a path
    )""",
    re.IGNORECASE | re.VERBOSE,
)
_AFTER_A_LINK: Final = ".,;:!?)]}'\"\u2026\u3002\u201d\u2019\u00bb"
_HOST: Final = re.compile(r"^(?:[a-z][a-z0-9+.-]*://)?(?:[^/?#@]*@)?([^/?#:]*)", re.IGNORECASE)


def links(text: str) -> tuple[str, ...]:
    """What a site may make a link of, each once, in their order. Rather one too many: "a.txt" is one as well."""
    found = (m.group(0).rstrip(_AFTER_A_LINK) for m in _LINK.finditer(text))
    return tuple(dict.fromkeys(found))


def name_ends(link: str) -> int:
    """Where in a link the name of the site ends: what stands there says whose it is."""
    host = _HOST.match(link)
    return host.end() if host else 0


def is_odd(link: str) -> bool:
    """Whether a link's name can be taken for another: letters that are not plain Latin, their coded form, only numbers,
    or a name in front of an @, where the real one comes only after it."""
    host = _HOST.match(link)
    name = host.group(1).lower() if host else link
    authority = re.split(r"[/?#]", link.split("://", 1)[-1], maxsplit=1)[0]
    numbers = re.fullmatch(r"[\d.]+", name) is not None
    return not name.isascii() or "xn--" in name or numbers or ("://" in link and "@" in authority)


# --- Side by side ---------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Row:
    """One line of a side-by-side view. `None`: there is no line on that side."""

    kind: Literal["same", "changed", "removed", "added"]
    before: str | None
    after: str | None


@dataclass(frozen=True, slots=True)
class Span:
    """A piece of a line, and whether it is one that changed."""

    text: str
    changed: bool


@dataclass(frozen=True, slots=True)
class Fold:
    """Lines that are the same on both sides and are not shown at first."""

    rows: tuple[Row, ...]


_WORD: Final = re.compile(r"\s+|\w+|[^\w\s]")
_ALIKE: Final = 0.35  # less than this in common, and two lines are not two states of one
_WORTH_COMPARING: Final = 40_000  # so many pairs; beyond, all of it counts as changed instead of taking minutes

_Step = tuple[bool, int, int, int, int]  # equal or not, and from where to where on both sides


def _steps(old: Sequence[str], new: Sequence[str]) -> list[_Step]:
    """What is equal and what is not. First what both begin and end with: the rest is mostly short then."""
    most = min(len(old), len(new))
    head = next((i for i in range(most) if old[i] != new[i]), most)
    tail = next((i for i in range(most - head) if old[-1 - i] != new[-1 - i]), most - head)
    a, b = old[head : len(old) - tail], new[head : len(new) - tail]
    steps: list[_Step] = [(True, 0, head, 0, head)]
    if len(a) * len(b) <= _WORTH_COMPARING:
        for tag, a0, a1, b0, b1 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
            steps.append((tag == "equal", head + a0, head + a1, head + b0, head + b1))
    else:
        steps.append((False, head, head + len(a), head, head + len(b)))
    steps.append((True, len(old) - tail, len(old), len(new) - tail, len(new)))
    return [s for s in steps if s[1] < s[2] or s[3] < s[4]]


def side_by_side(before: str, after: str) -> tuple[Row, ...]:
    """Both texts, line by line, with equal lines beside each other."""
    old, new = before.split("\n"), after.split("\n")
    rows: list[Row] = []
    for equal, a0, a1, b0, b1 in _steps(old, new):
        if equal:
            rows += [Row("same", line, line) for line in old[a0:a1]]
            continue
        left, right = old[a0:a1], new[b0:b1]
        for i in range(max(len(left), len(right))):
            x = left[i] if i < len(left) else None
            y = right[i] if i < len(right) else None
            both = x is not None and y is not None
            rows.append(
                Row("changed" if both and x != y else "same" if both else "removed" if y is None else "added", x, y)
            )
    return tuple(rows)


def by_words(before: str, after: str) -> tuple[tuple[Span, ...], tuple[Span, ...]]:
    """Two states of one line, with only the words marked that are not in both."""
    old, new = _WORD.findall(before), _WORD.findall(after)
    steps = _steps(old, new)
    alike = sum(len("".join(old[a0:a1])) for equal, a0, a1, _, _ in steps if equal)
    if 2 * alike < _ALIKE * (len(before) + len(after)):
        return (Span(before, True),), (Span(after, True),)
    left = tuple(Span("".join(old[a0:a1]), not equal) for equal, a0, a1, _, _ in steps if a0 < a1)
    right = tuple(Span("".join(new[b0:b1]), not equal) for equal, _, _, b0, b1 in steps if b0 < b1)
    return left, right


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
