"""What tkinter does not have: tags in little frames, and a button that looks the same everywhere."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import font as tkfont
from typing import Final

from night_editor.look import Edition
from night_editor.text import reveal

_CORNER: Final = 9


class Fonts:
    """A paper's two families: one for what is printed, one for what is said beside it."""

    def __init__(self, root: tk.Tk) -> None:
        there = {f.lower() for f in tkfont.families(root)}

        def first(*names: str) -> str:
            return next((n for n in names if n.lower() in there), "TkDefaultFont")

        serif = first("Georgia", "Charter", "Times New Roman", "DejaVu Serif")
        plain = first("Segoe UI", "Helvetica Neue", "Inter", "Cantarell", "DejaVu Sans")
        self.masthead = tkfont.Font(root, family=serif, size=24, weight="bold")
        self.headline = tkfont.Font(root, family=serif, size=16, weight="bold")
        self.quote = tkfont.Font(root, family=serif, size=11, slant="italic")
        self.text = tkfont.Font(root, family=plain, size=10)
        self.bold = tkfont.Font(root, family=plain, size=10, weight="bold")
        self.small = tkfont.Font(root, family=plain, size=9)
        self.label = tkfont.Font(root, family=plain, size=8, weight="bold")


class Chips(tk.Canvas):
    """The tags as they would be, in their order, and then those that go. As many on a line as fit."""

    def __init__(self, parent: tk.Misc, look: Edition, font: tkfont.Font, before: list[str], after: list[str]) -> None:
        super().__init__(parent, bg=look.sheet, highlightthickness=0, height=10)
        self._look, self._font = look, font
        self._tags = [(t, "same" if t in before else "new") for t in after]
        self._tags += [(t, "gone") for t in before if t not in after]

    def draw(self, width: int) -> None:
        """Never past the right edge: a tag that is wider than the line is broken into as many as it needs."""
        self.delete("all")
        look, font = self._look, self._font
        colours = {"new": look.new_word, "gone": look.gone_word, "same": look.chip}
        pad, gap, line = 11, 7, font.metrics("linespace")
        most = max(60, width - 2 * pad)
        x = y = row = 0
        for tag, kind in self._tags:
            text = {"new": "+ ", "gone": "\u2212 "}.get(kind, "") + reveal(tag)
            piece = self.create_text(0, 0, text=text, font=font, fill=look.ink, anchor="nw", width=most)
            left, top, right, bottom = self.bbox(piece)
            w, h = right - left + 2 * pad, bottom - top + 9
            if x and x + w > width:
                x, y, row = 0, y + row + gap, 0
            self.tag_lower(self._frame(x, y, x + w, y + h, colours[kind]), piece)
            self.coords(piece, x + pad, y + 4)
            if kind == "gone":
                for n in range(round((bottom - top) / line)):
                    middle = y + 4 + int((n + 0.55) * line)
                    self.create_line(x + pad, middle, x + w - pad, middle, fill=look.ink)
            x, row = x + w + gap, max(row, h)
        self.configure(height=y + row + 1)

    def _frame(self, x: int, y: int, a: int, b: int, fill: str) -> int:
        r = _CORNER
        top, right = (x + r, y, a - r, y, a, y), (a, y + r, a, b - r, a, b)
        bottom, left = (a - r, b, x + r, b, x, b), (x, b - r, x, y + r, x, y)
        return self.create_polygon((*top, *right, *bottom, *left), smooth=True, fill=fill, outline="")


class Button(tk.Frame):
    """One word to press. A click or the space bar presses it; Return never does."""

    def __init__(
        self, parent: tk.Misc, look: Edition, font: tkfont.Font, word: str, run: Callable[[], None], *, strong: bool
    ) -> None:
        self._look, self._run, self._awake = look, run, True
        self._back, self._front = (look.ink, look.paper) if strong else (look.sheet, look.ink)
        self._edge = look.ink if strong else look.soft
        super().__init__(parent, bg=self._edge, takefocus=1, cursor="hand2")
        self._word = tk.Label(
            self, text=word, font=font, bg=self._back, fg=self._front, width=max(11, len(word)), pady=9
        )
        self._word.pack(padx=2, pady=2)
        self._word.bind("<ButtonRelease-1>", self._released)
        self.bind("<space>", lambda _: self.press())
        self.bind("<FocusIn>", lambda _: self.configure(bg=look.lamp))
        self.bind("<FocusOut>", lambda _: self.configure(bg=self._edge))
        self.bind("<Enter>", lambda _: self._colour(hot=True))
        self.bind("<Leave>", lambda _: self._colour(hot=False))

    @property
    def awake(self) -> bool:
        return self._awake

    @awake.setter
    def awake(self, on: bool) -> None:
        self._awake = on
        self.configure(cursor="hand2" if on else "arrow")
        self._colour(hot=False)

    def _colour(self, *, hot: bool) -> None:
        look = self._look
        if not self._awake:
            self._word.configure(bg=look.paper, fg=look.soft)
        elif hot:
            self._word.configure(bg=look.lamp, fg=look.paper)
        else:
            self._word.configure(bg=self._back, fg=self._front)

    def _released(self, event: tk.Event[tk.Label]) -> None:
        if 0 <= event.x < self._word.winfo_width() and 0 <= event.y < self._word.winfo_height():
            self.press()

    def press(self) -> None:
        if self._awake:
            self._run()
