"""The window that asks. A program of its own: it gets a proof on its input and answers on its output.

- "No" is what is chosen, and Return, Escape, closing the window and waiting too long all mean No.
- For a moment nothing is an answer: a window that jumps up under a click or a keystroke was not read yet.
- "Yes" sleeps until every change has been on the screen: nobody says yes to what they could not see.
- Below the answer to a comment there is a third button, for "this one needs no answer". It is a No as well.
- Nothing here can change a video. It only says what the person did.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
from collections.abc import Callable
from datetime import datetime
from io import BytesIO
from tkinter import font as tkfont
from typing import Final

from PIL import Image

from night_editor.look import DAY, NIGHT, Edition, dark_title_bar, sharp, system_is_dark
from night_editor.parts import Button, Chips, Fonts
from night_editor.picture import KINDS
from night_editor.proof import Change, Picture, Proof
from night_editor.screen import Screen
from night_editor.text import Fold, Row, Span, by_words, folded, reveal, side_by_side, without_gaps

SLEEP_MS: Final = 1200
PATIENCE: Final = 20  # seconds until it has to be visible
LATE: Final = 3  # what it says to the system if it is not
LINES_LEAST: Final = 5
LINES_MOST: Final = 24
SAID_MOST: Final = 7  # lines of the comment that is answered; the rest can be scrolled to
CHANGED: Final = ("gone line", "gone word", "new line", "new word", "fresh word")
NOTES_MOST: Final = 4
PAD: Final = 8  # above and below a long text; what stands in there is cut off
SIDES: Final = (("Before", "gone"), ("After", "new"))
EDGE: Final = 28
INSET: Final = 14
PICTURE_HIGH: Final = 300
VIDEO_WIDE, VIDEO_HIGH, VIDEO_LEAST = 380, 440, 150
MOST: Final = 0.9  # of the screen's height
TITLE_BAR: Final = 44
BETWEEN: Final = 18


class Window:
    def __init__(self, proof: Proof, seconds: int, edition: Edition | None = None) -> None:
        sharp()
        self.said = "nobody"
        self._all = self._left = seconds
        self.look = look = edition or (NIGHT if system_is_dark() else DAY)
        self.root = root = _open()
        root.attributes("-alpha", 0.0)  # until everything is in its place
        late = threading.Timer(PATIENCE, os._exit, (LATE,))  # nobody can answer what they cannot see
        late.daemon = True
        late.start()
        root.title("Night Editor")
        root.configure(bg=look.paper)
        self.fonts = Fonts(root)
        self._headlines: list[tk.Text] = []
        self._columns: list[tk.Text] = []
        self._quoted: list[tk.Text] = []
        self._chips: list[Chips] = []
        self._firm: list[tk.Frame] = []  # sheets that cannot scroll, so they have to be there whole
        self._drawn: list[tuple[tk.Label, tk.PhotoImage]] = []
        # For each column the changed characters that were not on the screen yet, by their number. None: not looked for
        # yet, which is not the same as none.
        self._unseen: list[set[int]] | None = None
        self._slept = self._seen_all = self._looking = False
        self._width = 0
        self._column = 0  # what the video beside the texts takes of it
        self.screen: Screen | None = None

        self._foot(root, proof)  # first, so that a small screen never cuts it off
        self._masthead(root)
        self._question(root, proof)
        self._warnings(root, proof)
        self._body(root, proof)

        root.bind("<Return>", lambda _: self._refuse())
        root.bind("<Escape>", lambda _: self._refuse())
        root.protocol("WM_DELETE_WINDOW", self._refuse)
        self._place(root)
        late.cancel()
        self._note_changes()
        root.bind("<Configure>", self._resized)
        root.after(SLEEP_MS, self._wake)
        self._tick()

    def ask(self) -> str:
        self.root.mainloop()
        return self.said

    # --- Words on paper ----------------------------------------------------------------------------------------------

    def _label(self, parent: tk.Misc, text: str, font: tkfont.Font, color: str = "", bg: str = "") -> tk.Label:
        ink, paper = color or self.look.ink, bg or self.look.paper
        return tk.Label(parent, text=text, font=font, fg=ink, bg=paper, justify="left", anchor="w")

    def _wrapped(self, parent: tk.Misc, text: str, font: tkfont.Font, color: str = "", bg: str = "") -> tk.Label:
        """Lines as long as there is room. It asks for no room itself (`width=1`): two of these side by side once took a
        pixel from each other in turn, for ever, and the window never got as far as being visible."""
        label = self._label(parent, text, font, color, bg)
        label.configure(width=1)
        label.bind("<Configure>", lambda e: label.configure(wraplength=max(200, e.width - 4)))
        return label

    def _text(self, parent: tk.Misc, font: tkfont.Font) -> tk.Text:
        look = self.look
        text = tk.Text(parent, width=40, height=1, wrap="word", font=font, takefocus=0, cursor="arrow")
        text.configure(bg=look.sheet, fg=look.ink, relief="flat", highlightthickness=0)
        text.configure(padx=14, pady=PAD, spacing1=1, spacing3=1)
        text.tag_configure("gone line", background=look.gone_line)
        text.tag_configure("new line", background=look.new_line)
        text.tag_configure("gone word", background=look.gone_word)
        text.tag_configure("new word", background=look.new_word)
        text.tag_configure("fold", foreground=look.soft, justify="center", spacing1=6, spacing3=6)
        return text

    @staticmethod
    def _write(text: tk.Text, spans: tuple[Span, ...], side: str) -> None:
        for span in spans:
            text.insert("end", span.text, (f"{side} line", f"{side} word") if span.changed else (f"{side} line",))

    # --- The top of the page -----------------------------------------------------------------------------------------

    def _masthead(self, root: tk.Tk) -> None:
        look, small = self.look, self.fonts.small
        top = self._top = tk.Frame(root, bg=look.paper)
        top.pack(fill="x", padx=EDGE, pady=(18, 0))
        self._label(top, "Night Editor", self.fonts.masthead).pack()
        tk.Frame(top, bg=look.ink, height=2).pack(fill="x", pady=(6, 2))
        tk.Frame(top, bg=look.ink, height=1).pack(fill="x")
        strip = tk.Frame(top, bg=look.paper)
        strip.pack(fill="x", pady=4)
        strip.columnconfigure((0, 1, 2), weight=1, uniform="strip")
        now = datetime.now()
        self._label(strip, look.name, small, look.soft).grid(row=0, column=0, sticky="w")
        self._label(strip, f"{now:%A, %B} {now.day}, {now.year}", small, look.soft).grid(row=0, column=1)
        self._label(strip, "Proof, not yet printed", small, look.soft).grid(row=0, column=2, sticky="e")
        tk.Frame(top, bg=look.rule, height=1).pack(fill="x")

    def _question(self, root: tk.Tk, proof: Proof) -> None:
        look, fonts = self.look, self.fonts
        box = tk.Frame(root, bg=look.paper)
        box.pack(fill="x", padx=EDGE, pady=(14, 0))
        self._wrapped(box, proof.question, fonts.headline).pack(fill="x")
        self._wrapped(box, reveal(proof.target), fonts.bold).pack(fill="x", pady=(3, 0))
        if proof.url:
            self._label(box, proof.url, fonts.small, look.soft).pack(fill="x")
        if not proof.reason:
            return
        quote = tk.Frame(box, bg=look.paper)
        quote.pack(fill="x", pady=(12, 0))
        tk.Frame(quote, bg=look.lamp, width=3).pack(side="left", fill="y")
        words = tk.Frame(quote, bg=look.paper)
        words.pack(side="left", fill="x", expand=True, padx=(10, 0))
        self._wrapped(words, reveal(proof.reason), fonts.quote).pack(fill="x")
        self._label(words, "The reason your AI gives", fonts.small, look.soft).pack(fill="x")

    def _warnings(self, root: tk.Tk, proof: Proof) -> None:
        """What can deceive is always there, whole. Of the rest as much as leaves room for the texts."""
        alarms, notes = proof.alarms, proof.notes
        if not alarms and not notes:
            return
        look = self.look
        box = tk.Frame(root, bg=look.alert_sheet)
        box.pack(fill="x", padx=EDGE, pady=(14, 2))
        tk.Frame(box, bg=look.alert, width=3).pack(side="left", fill="y")
        lines = tk.Frame(box, bg=look.alert_sheet)
        lines.pack(side="left", fill="x", expand=True, padx=10, pady=7)
        more = [f"and {len(notes) - NOTES_MOST} more links below"] if len(notes) > NOTES_MOST else []
        for i, text in enumerate([*alarms, *notes[:NOTES_MOST], *more]):
            said = f"\u25b2 {text}" if i < len(alarms) else text
            self._wrapped(lines, said, self.fonts.bold, look.alert, look.alert_sheet).pack(fill="x")
        self._firm.append(box)

    # --- The changes -------------------------------------------------------------------------------------------------

    def _body(self, root: tk.Tk, proof: Proof) -> None:
        body = tk.Frame(root, bg=self.look.paper)
        body.pack(fill="both", expand=True, padx=EDGE, pady=(2, 10))
        if proof.moving or proof.still:
            body = self._beside_the_video(body, proof)
        for picture in proof.pictures:
            self._picture(self._sheet(body, "Picture", grows=False), picture)
        show = {"Title": self._title, "Tags": self._tags}
        show |= dict.fromkeys(("Spoken language", "Visibility"), self._short)
        if proof.video:  # nothing was there before, so there is nothing to compare
            show = {"Title": self._new_title, "Tags": self._new_tags}
        if proof.answers:
            self._quote(self._sheet(body, "What it answers", grows=False), proof.answers)
        fresh = proof.video or any(change.field in {"Comment", "Answer"} for change in proof.changes)
        rest = self._new_long if fresh else self._long
        for change in proof.changes:
            sheet = self._sheet(body, change.field, grows=change.field not in show)
            show.get(change.field, rest)(sheet, change)
        if proof.words:
            self._new_long(self._sheet(body, "Description, as it is", grows=True), Change("", "", proof.words), "")

    def _sheet(self, body: tk.Frame, name: str, *, grows: bool) -> tk.Frame:
        look = self.look
        self._label(body, name.upper(), self.fonts.label, look.soft).pack(fill="x", pady=(12, 4))
        sheet = tk.Frame(body, bg=look.sheet, highlightthickness=1, highlightbackground=look.rule)
        sheet.pack(fill="both" if grows else "x", expand=grows)
        if not grows:
            self._firm.append(sheet)
        return sheet

    def _title(self, sheet: tk.Frame, change: Change) -> None:
        self._over_each_other(sheet, change, self.fonts.headline, top=13)

    def _short(self, sheet: tk.Frame, change: Change) -> None:
        self._over_each_other(sheet, change, self.fonts.text, top=9)

    def _over_each_other(self, sheet: tk.Frame, change: Change, font: tkfont.Font, top: int) -> None:
        """Like a headline, the old one over the new one."""
        sheet.columnconfigure(1, weight=1)
        states = by_words(reveal(change.before), reveal(change.after))
        for i, ((name, side), spans) in enumerate(zip(SIDES, states, strict=True)):
            label = self._label(sheet, name, self.fonts.small, self.look.soft, self.look.sheet)
            label.grid(row=i, column=0, sticky="nw", padx=(14, 4), pady=(top, 0))
            text = self._text(sheet, font)
            self._write(text, spans, side)
            text.configure(state="disabled")
            text.grid(row=i, column=1, sticky="ew")
            text.bind("<Configure>", lambda _: self.root.after_idle(self._break_lines))
            self._headlines.append(text)

    def _beside_the_video(self, body: tk.Frame, proof: Proof) -> tk.Frame:
        """The video on the left, moving if its file is here. Gives back the place for the rest, on its right."""
        look, fonts, moving = self.look, self.fonts, proof.moving
        side = tk.Frame(body, bg=look.paper)
        side.pack(side="left", fill="y", padx=(0, BETWEEN))
        sheet = self._sheet(side, "Video", grows=False)
        said = [moving.file, proof.video.about, proof.video.settings] if moving and proof.video else []
        words = []
        for i, text in enumerate(said):
            label = self._label(sheet, reveal(text), fonts.small, "" if i < len(said) - 1 else look.soft, look.sheet)
            label.pack(fill="x", padx=INSET, pady=(8 if i == 0 else 2, 0))
            words.append(label)
        buttons = tk.Frame(sheet, bg=look.sheet)
        buttons.pack(fill="x", padx=INSET, pady=INSET)
        if moving:
            play = Button(buttons, look, fonts.bold, "Play", self._once_awake(lambda: _play(moving.file)), strong=False)
            play.pack(side="left")
        if proof.url:
            watch = Button(
                buttons, look, fonts.bold, "Watch", self._once_awake(lambda: _watch(proof.url)), strong=False
            )
            watch.pack(side="left", padx=(BETWEEN if moving else 0, 0))

        shape = (moving.width, moving.height) if moving else _shape(proof.still)
        size, least = self._size_of_the_video(side, words, shape)
        picture: tk.Widget
        if moving:
            picture = self.screen = Screen(sheet, look, fonts.small, moving, size, least, self._look_around)
        else:
            drawn = _photo(self.root, proof.still, *size)
            picture = tk.Label(sheet, image=drawn, bg=look.sheet, borderwidth=0)
            self._drawn.append((picture, drawn))
        picture.pack(padx=INSET, pady=(INSET, 0), before=words[0] if words else buttons)
        self.root.update_idletasks()
        self._column = side.winfo_reqwidth() + BETWEEN
        rest = tk.Frame(body, bg=look.paper)
        rest.pack(side="left", fill="both", expand=True)
        return rest

    def _size_of_the_video(
        self, side: tk.Frame, words: list[tk.Label], shape: tuple[int, int]
    ) -> tuple[tuple[int, int], int]:
        """As large as there is room for, now that all that stands around it is there and can be measured. It was a
        guess once: one more line above, and nobody could say yes. Also how wide its column is at least."""
        root, unit = self.root, self.root.winfo_fpixels("1i") / 96
        wide, full, least = (round(n * unit) for n in (VIDEO_WIDE, VIDEO_HIGH, VIDEO_LEAST))
        bar = INSET + max(14, self.fonts.small.metrics("linespace"))
        most = int(root.winfo_screenheight() * MOST)
        root.geometry(f"{_width(root)}x{most}+0+0")

        def fitting() -> tuple[int, int]:
            root.update()  # what wraps knows its lines only now
            room, high = most - root.winfo_reqheight() + side.winfo_reqheight(), full
            while True:
                size = _within(*shape, wide, high)
                for label in words:
                    label.configure(wraplength=max(size[0], least))
                root.update_idletasks()
                over = side.winfo_reqheight() + bar + size[1] - room
                if over <= 0 or high <= least:
                    return size
                high = max(least, min(high, size[1]) - over)

        size = fitting()
        if size != _within(*shape, wide, full):  # the name of the paper is the first to go
            self._top.pack_forget()
            size = fitting()
        return size, least

    def _new_title(self, sheet: tk.Frame, change: Change) -> None:
        sheet.columnconfigure(0, weight=1)
        text = self._text(sheet, self.fonts.headline)
        text.insert("end", reveal(change.after), ("fresh word",))
        text.configure(state="disabled")
        text.grid(row=0, column=0, sticky="ew")
        text.bind("<Configure>", lambda _: self.root.after_idle(self._break_lines))
        self._headlines.append(text)

    def _new_tags(self, sheet: tk.Frame, change: Change) -> None:
        self._tags(sheet, Change(change.field, change.after, change.after))

    def _new_long(self, sheet: tk.Frame, change: Change, tag: str = "fresh word") -> None:
        sheet.columnconfigure(0, weight=1)
        sheet.rowconfigure(1, weight=1)
        text = self._text(sheet, self.fonts.text)
        text.insert("end", reveal(change.after), (tag,) if tag else ())
        text.configure(state="disabled")
        text.grid(row=1, column=0, sticky="nsew")
        self._scroll_together(sheet, [text])
        self._columns.append(text)

    def _quote(self, sheet: tk.Frame, words: str) -> None:
        """What somebody else has written. As high as it is, up to a point: it must not push the answer away. All of it
        has to be seen: a Yes to the first line can be a Yes to the last as well."""
        sheet.columnconfigure(0, weight=1)
        text = self._text(sheet, self.fonts.text)
        text.insert("end", without_gaps(reveal(words)))
        text.configure(state="disabled")
        text.grid(row=1, column=0, sticky="nsew")
        self._scroll_together(sheet, [text])
        self._quoted.append(text)

    def _picture(self, sheet: tk.Frame, picture: Picture) -> None:
        """Side by side, both as large as there is room, drawn from the very bytes that are kept and sent."""
        look = self.look
        sheet.columnconfigure((0, 1), weight=1, uniform="half")
        wide = (_width(self.root) - 2 * EDGE - 5 * INSET) // 2
        high = round(PICTURE_HIGH * self.root.winfo_fpixels("1i") / 96)
        sides = ((picture.before, picture.about_before), (picture.after, picture.about_after))
        for column, ((name, _), (data, about)) in enumerate(zip(SIDES, sides, strict=True)):
            label = self._label(sheet, name, self.fonts.small, look.soft, look.sheet)
            label.grid(row=0, column=column, sticky="w", padx=INSET, pady=(8, 4))
            drawn = _photo(self.root, data, wide, high)
            place = tk.Label(sheet, image=drawn, bg=look.sheet, borderwidth=0)
            place.grid(row=1, column=column, sticky="nw", padx=INSET)
            self._drawn.append((place, drawn))
            words = self._wrapped(sheet, reveal(about), self.fonts.small, look.soft, look.sheet)
            words.grid(row=2, column=column, sticky="ew", padx=INSET, pady=(4, 10))

    def _tags(self, sheet: tk.Frame, change: Change) -> None:
        before, after = ([t for t in s.split("\n") if t] for s in (change.before, change.after))
        chips = Chips(sheet, self.look, self.fonts.text, before, after)
        chips.pack(fill="x", padx=INSET, pady=12)
        self._chips.append(chips)

    def _long(self, sheet: tk.Frame, change: Change) -> None:
        """Side by side, with what stays the same folded away until somebody wants to see it."""
        look = self.look
        sheet.columnconfigure((0, 2), weight=1, uniform="half")
        sheet.rowconfigure(1, weight=1)
        tk.Frame(sheet, bg=look.rule, width=1).grid(row=0, column=1, rowspan=2, sticky="ns")
        texts = []
        for column, (name, _) in zip((0, 2), SIDES, strict=True):
            label = self._label(sheet, name, self.fonts.small, look.soft, look.sheet)
            label.grid(row=0, column=column, sticky="w", padx=14, pady=(8, 0))
            text = self._text(sheet, self.fonts.text)
            text.grid(row=1, column=column, sticky="nsew")
            texts.append(text)
        self._fill(texts, folded(side_by_side(reveal(change.before), reveal(change.after))))
        self._scroll_together(sheet, texts)
        self._columns += texts

    def _fill(self, texts: list[tk.Text], parts: tuple[Row | Fold, ...]) -> None:
        def unfold(_: object) -> None:
            self._fill(texts, tuple(r for p in parts for r in (p.rows if isinstance(p, Fold) else (p,))))
            self._note_changes()

        for i, (text, (_, side)) in enumerate(zip(texts, SIDES, strict=True)):
            text.configure(state="normal")
            text.delete("1.0", "end")
            for n, part in enumerate(parts):
                if n:
                    text.insert("end", "\n")
                if isinstance(part, Fold):
                    text.insert("end", f"{len(part.rows)} lines stay as they are \u00b7 show them", ("fold",))
                elif part.kind == "same":
                    text.insert("end", part.before or "")
                elif part.before is not None and part.after is not None:
                    self._write(text, by_words(part.before, part.after)[i], side)
                else:
                    line = part.before if i == 0 else part.after
                    self._write(text, () if line is None else (Span(line or "\u00b6", True),), side)
            text.tag_bind("fold", "<Button-1>", unfold)
            for event, cursor in (("<Enter>", "hand2"), ("<Leave>", "arrow")):
                text.tag_bind("fold", event, lambda _, t=text, c=cursor: t.configure(cursor=c))  # type: ignore[misc]
            text.configure(state="disabled")

    def _scroll_together(self, sheet: tk.Frame, texts: list[tk.Text]) -> None:
        look = self.look
        rail = tk.Canvas(sheet, width=10, height=1, bg=look.sheet, highlightthickness=0)
        rail.grid(row=1, column=3, sticky="ns", padx=(0, 2), pady=2)
        seen = [0.0, 1.0]

        def draw() -> None:
            rail.delete("all")
            if seen[1] - seen[0] < 1:
                top, end = (int(s * rail.winfo_height()) for s in seen)
                rail.create_line(5, top + 4, 5, end - 4, width=6, fill=look.soft, capstyle="round")

        def moved(first: float, last: float) -> None:
            seen[:] = [float(first), float(last)]
            for t in texts:
                t.yview_moveto(first)
            draw()
            self.root.after_idle(self._look_around)

        def dragged(event: tk.Event[tk.Canvas]) -> None:
            half = (seen[1] - seen[0]) / 2
            for t in texts:
                t.yview_moveto(event.y / max(1, rail.winfo_height()) - half)

        for t in texts:
            t.configure(yscrollcommand=moved)
        rail.bind("<Configure>", lambda _: draw())
        rail.bind("<Button-1>", dragged)
        rail.bind("<B1-Motion>", dragged)

    # --- What was seen -----------------------------------------------------------------------------------------------

    def _note_changes(self) -> None:
        """Where the columns have changes. They count as unseen until they stood on the screen."""
        self._unseen = []
        for text in self._columns:
            changed: set[int] = set()
            for tag in CHANGED:
                places = [_number(text, str(p)) for p in text.tag_ranges(tag)]
                for start, end in zip(places[::2], places[1::2], strict=True):
                    changed.update(range(start, end))
            self._unseen.append(changed)
        self._unseen += [set(range(_number(text, "end -1 chars"))) for text in self._quoted]
        self._look_around()

    def _resized(self, event: tk.Event[tk.Misc]) -> None:
        """At another width the lines break elsewhere, and what cannot scroll needs another height."""
        if event.widget is self.root and event.width != self._width:
            self._width = event.width
            self.root.after_idle(self._break_lines)
        self.root.after_idle(self._look_around)

    def _break_lines(self) -> None:
        for headline in self._headlines:
            headline.configure(height=_lines(headline))
        for quoted in self._quoted:
            quoted.configure(height=min(_lines(quoted), SAID_MOST))
        for chips in self._chips:
            chips.draw(self._width - self._column - 2 * (EDGE + INSET + 1))
        self.root.after_idle(self._look_around)

    def _look_around(self) -> None:
        if self._unseen is None or self._looking or not self.root.winfo_viewable():
            return
        self._looking = True  # the next line can lead back here
        self.root.update_idletasks()  # until then, parts can still have the size they had before
        settled = all(_lines(h) <= int(h.cget("height")) for h in self._headlines)  # at the width they have now
        settled = settled and all(p.winfo_width() >= d.width() for p, d in self._drawn)
        self._looking = False
        foot = self._foot_line.winfo_rooty()
        for text, unseen in zip([*self._columns, *self._quoted], self._unseen, strict=True):
            unseen.difference_update(_on_screen(text, foot))
        whole = settled and all(_is_whole(s, foot) for s in self._firm)
        room = whole and all(c.winfo_viewable() for c in self._columns)
        opened = self.screen is None or self.screen.settled
        self._seen_all = self._seen_all or (whole and opened and not any(self._unseen))
        if self._seen_all:
            self._hint = ""
        elif not room:
            self._hint = "Make the window larger first"
        elif any(self._unseen):
            self._hint = "Scroll to see everything first"
        else:
            self._hint = "The video is being opened"
        self._yes.awake = self._slept and self._seen_all

    # --- The answer --------------------------------------------------------------------------------------------------

    def _foot(self, root: tk.Tk, proof: Proof) -> None:
        look, bold = self.look, self.fonts.bold
        self._bar = tk.Canvas(root, height=3, bg=look.rule, highlightthickness=0)
        self._bar.pack(side="bottom", fill="x")
        foot = tk.Frame(root, bg=look.paper)
        foot.pack(side="bottom", fill="x", padx=EDGE, pady=(4, 16))
        self._foot_line = foot
        self._hint = ""
        self._clock = self._label(foot, "", self.fonts.small, look.soft)
        self._clock.pack(side="left")
        self._yes = Button(foot, look, bold, "Yes", lambda: self._answer("yes"), strong=False)
        self._yes.awake = False
        self._yes.pack(side="right")
        self._no = Button(foot, look, bold, "No", self._refuse, strong=True)
        self._no.pack(side="right", padx=(0, 12))
        self._done: Button | None = None
        if proof.answers:
            self._done = Button(foot, look, self.fonts.small, "Needs no answer", self._put_away, strong=False)
            self._done.pack(side="right", padx=(0, 12), fill="y")

    def _once_awake(self, run: Callable[[], None]) -> Callable[[], None]:
        """For a button that opens something: not by a click that was meant for another window."""
        return lambda: run() if self._slept else None

    def _refuse(self) -> None:
        """A No lasts for the day, so one that was typed into another window a moment ago does not count."""
        if self._slept:
            self._answer("no")

    def _put_away(self) -> None:
        if self._slept:
            self._answer("done")

    def _wake(self) -> None:
        self._slept = True
        self._look_around()

    def _tick(self) -> None:
        if self._left <= 0:
            self._answer("nobody" if self._yes.awake else "asleep")
            return
        left = f"{self._left // 60}:{self._left % 60:02d}"
        said = (
            f"{self._hint}. No in {left}" if self._hint else f"Enter is No. Without an answer it is a No too, in {left}"
        )
        self._clock.configure(text=said, fg=self.look.lamp if self._hint else self.look.soft)
        self._bar.delete("all")
        width = self._bar.winfo_width() * self._left // self._all
        self._bar.create_rectangle(0, 0, width, 3, fill=self.look.lamp, width=0)
        self._left -= 1
        self._next = self.root.after(1000, self._tick)
        if not self._seen_all:  # on a busy computer a part can find its place after the last look
            self._look_around()

    def _answer(self, word: str) -> None:
        self.said = word
        self.root.after_cancel(self._next)
        self.root.destroy()

    # --- Its place on the screen -------------------------------------------------------------------------------------

    def _place(self, root: tk.Tk) -> None:
        """As high as the texts need, now that it is known where their lines break, and never higher than the screen."""
        wide, high = root.winfo_screenwidth(), root.winfo_screenheight()
        unit = root.winfo_fpixels("1i") / 96
        w, most = _width(root), int(high * MOST)
        self._width = w
        root.geometry(f"{w}x{most}+{(wide - w) // 2}+0")
        root.update()
        self._break_lines()
        self._share_out(root, most)
        root.update_idletasks()
        if root.winfo_reqheight() > most:  # the name of the paper is the first to go
            self._top.pack_forget()
            self._share_out(root, most)
        root.update_idletasks()
        if root.winfo_reqheight() > most:  # then all of the screen, rather than a Yes that never wakes
            most = max(most, high - int(TITLE_BAR * unit))
        h = min(root.winfo_reqheight(), most)
        root.geometry(f"{w}x{h}+{(wide - w) // 2}+{max(0, high - int(TITLE_BAR * unit) - h) // 3}")
        root.minsize(int(640 * unit), int(380 * unit))
        root.attributes("-topmost", True)
        if self.look is NIGHT:
            dark_title_bar(root.winfo_id())
        root.update()
        root.attributes("-alpha", 1.0)
        root.lift()
        self._no.focus_force()

    def _share_out(self, root: tk.Tk, most: int) -> None:
        """The long texts get what the others leave: whatever cannot scroll comes first."""
        if not self._columns:
            return
        line = self.fonts.text.metrics("linespace")
        wanted = -(-max(map(_pixels, self._columns)) // line)
        for text in self._columns:
            text.configure(height=min(wanted, LINES_LEAST))
        root.update_idletasks()
        room = max(0, most - root.winfo_reqheight()) // line
        for text in self._columns:
            text.configure(height=min(wanted, LINES_LEAST + room, LINES_MOST))


def _width(root: tk.Tk) -> int:
    return min(int(940 * root.winfo_fpixels("1i") / 96), int(root.winfo_screenwidth() * 0.92))


def _within(width: int, height: int, wide: int, high: int) -> tuple[int, int]:
    """The largest of the same shape that fits."""
    scale = min(wide / width, high / height)
    return max(2, round(width * scale)), max(2, round(height * scale))


def _shape(data: str) -> tuple[int, int]:
    with Image.open(BytesIO(base64.b64decode(data, validate=True)), formats=KINDS) as image:
        return image.size


def _photo(root: tk.Tk, data: str, wide: int, high: int) -> tk.PhotoImage:
    """A picture no larger than its place. Tk itself cannot read a JPEG."""
    with Image.open(BytesIO(base64.b64decode(data, validate=True)), formats=KINDS) as image:
        small = image.convert("RGB")
    small.thumbnail((wide, high), Image.Resampling.LANCZOS)
    out = BytesIO()
    small.save(out, "PNG")
    return tk.PhotoImage(master=root, data=base64.b64encode(out.getvalue()))


def _play(file: str) -> None:
    """In the program the user has for it. Only MP4, MOV and addresses at YouTube get this far."""
    if sys.platform == "win32":
        os.startfile(file)  # noqa: S606
    else:
        subprocess.Popen(["/usr/bin/open" if sys.platform == "darwin" else "xdg-open", file])


def _watch(url: str) -> None:
    """In the browser, where the user is signed in and sees their private videos too."""
    if re.fullmatch(r"https://www\.youtube\.com/watch\?v=[\w-]{11}", url):
        _play(url)


def _open() -> tk.Tk:
    """A window. On a busy Windows the first try can fail to find tkinter's own files; without a screen all do."""
    for left in (2, 1, 0):
        try:
            root = tk.Tk()
        except tk.TclError:
            if not left:
                raise
            time.sleep(0.3)
        else:
            break
    root.option_clear()  # colours and fonts from an X resource file could make a text invisible
    return root


def _pixels(text: tk.Text) -> int:
    """How high a text would like to be at the width it has."""
    text.update_idletasks()
    n = text.count("1.0", "end", "update", "ypixels")
    return int(n[0] if isinstance(n, tuple) else n or 1)


def _number(text: tk.Text, at: str) -> int:
    """How many characters stand before a place."""
    n = text.count("1.0", at, "chars")
    return int(n[0] if isinstance(n, tuple) else n or 0)


def _on_screen(text: tk.Text, foot: int) -> range:
    """The characters whose lines stand on the screen, whole and above the foot. Lines as they are broken here."""
    if not text.winfo_viewable():  # it would answer with its old size
        return range(0)
    low = min(text.winfo_height(), foot - text.winfo_rooty()) - PAD
    first = at = text.index("@0,0 display linestart")
    while (line := text.dlineinfo(at)) and line[1] + line[3] <= low:
        after = text.index(f"{at} +1 display lines display linestart")
        if text.compare(after, "<=", at):  # that was the last one
            at = "end"
            break
        if line[1] < PAD:
            first = after
        at = after
    return range(_number(text, first), _number(text, at))


def _is_whole(part: tk.Frame, foot: int) -> bool:
    """Whether a part that cannot scroll is on the screen with all it has."""
    high = part.winfo_height() >= part.winfo_reqheight() and part.winfo_rooty() + part.winfo_height() <= foot
    return bool(part.winfo_viewable()) and high


def _lines(text: tk.Text) -> int:
    """How many lines a text takes at the width it has."""
    text.update_idletasks()
    n = text.count("1.0", "end", "displaylines")
    return int(n[0] if isinstance(n, tuple) else n or 1)


def main() -> int:
    try:
        letter = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        proof = Proof.from_mapping(letter["proof"])
        answer = Window(proof, int(letter["seconds"])).ask()
        said = json.dumps({"answer": answer, "token": letter["token"], "proof": proof.fingerprint})
    except (ValueError, KeyError, TypeError, OSError, Image.DecompressionBombError, tk.TclError) as error:
        print(type(error).__name__, file=sys.stderr)
        return 1
    print(said)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
