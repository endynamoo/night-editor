"""The little screen in the window: shows what the projector draws, stands still at a click, and has a bar to jump."""

from __future__ import annotations

import json
import queue
import subprocess
import sys
import threading
import tkinter as tk
from collections.abc import Callable
from contextlib import suppress
from tkinter import font as tkfont
from typing import Final

from night_editor.look import Edition
from night_editor.projector import HEAD, PICTURES
from night_editor.proof import Moving

_AHEAD: Final = 3  # pictures drawn before they are needed
PATIENCE_MS: Final = 15_000  # until the first picture; a large file is read once before
NOTHING: Final = "Cannot be shown. Use Play"


class Screen(tk.Frame):
    """`settled`: a picture was there, or it says that none can be. Until then nobody has seen what it is about."""

    def __init__(
        self,
        parent: tk.Misc,
        look: Edition,
        font: tkfont.Font,
        film: Moving,
        size: tuple[int, int],
        least: int,
        tell: Callable[[], object],
    ) -> None:
        super().__init__(parent, bg=look.sheet)
        self._look, self._font, self._tell = look, font, tell
        self._size, self._wide, self._seconds = size, max(size[0], least), max(film.seconds, 0.1)
        self._high = max(14, font.metrics("linespace"))
        self.drawn = 0
        self.stands = self.settled = False
        self._number, self._at = 0, 0.0
        self.picture = tk.PhotoImage(master=self, width=size[0], height=size[1])
        self.face = tk.Label(self, image=self.picture, bg=look.rule, borderwidth=0, cursor="hand2")
        self.face.pack(anchor="w")
        self.bar = tk.Canvas(
            self, width=self._wide, height=self._high, bg=look.sheet, highlightthickness=0, cursor="hand2"
        )
        self.bar.pack(anchor="w")
        self.face.bind("<Button-1>", lambda _: self.stop_or_go())
        self.bar.bind("<Button-1>", self._jump)
        self.bar.bind("<B1-Motion>", self._jump)
        self._ready: queue.Queue[tuple[int, float, bytes] | None] = queue.Queue(_AHEAD)
        self._projector = subprocess.Popen(
            [sys.executable, "-I", "-m", "night_editor.projector"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self._say(json.dumps({"file": film.file, "sha256": film.sha256, "width": size[0], "height": size[1]}))
        threading.Thread(target=self._fetch, daemon=True).start()
        self._next = self.after(0, self._show)
        self._patience = self.after(PATIENCE_MS, self._give_up)

    def _say(self, line: str) -> None:
        if (ear := self._projector.stdin) is not None:
            with suppress(OSError):  # it has ended; the screen stays as it is
                ear.write(line.encode() + b"\n")
                ear.flush()

    def _fetch(self) -> None:
        """In a thread: a pipe that has nothing yet would stop the whole window."""
        long = HEAD.size + self._size[0] * self._size[1] * 3
        while (mouth := self._projector.stdout) and len(data := mouth.read(long)) == long:
            number, at = HEAD.unpack_from(data)
            self._ready.put((number, at, data[HEAD.size :]))
        self._ready.put(None)

    def _show(self) -> None:
        self._next = self.after(1000 // PICTURES, self._show)
        if self.stands and self.drawn:
            return
        if self.drawn:
            self.after_cancel(self._patience)
        try:
            while (got := self._ready.get_nowait()) and got[0] != self._number:
                pass  # from before the jump
        except queue.Empty:
            return
        if got is None:
            self._give_up()
            return
        _, self._at, points = got
        self.picture.configure(data=b"P6 %d %d 255\n" % self._size + points, format="PPM")
        self.drawn += 1
        self._draw_bar()
        self._settle()

    def _settle(self) -> None:
        if not self.settled:
            self.settled = True
            self._tell()

    def _give_up(self) -> None:
        """After the first picture this is only the end of the projector, and what stands there stays."""
        self.after_cancel(self._next)
        if not self.settled:
            self._end()
            self.bar.delete("all")
            self.bar.create_text(0, 0, anchor="nw", text=NOTHING, font=self._font, fill=self._look.lamp)
            self._settle()

    def _draw_bar(self) -> None:
        wide, middle = self._wide, self._high // 2
        self.bar.delete("all")
        self.bar.create_line(0, middle, wide, middle, width=4, fill=self._look.rule)
        self.bar.create_line(
            0, middle, int(wide * min(1, self._at / self._seconds)), middle, width=4, fill=self._look.lamp
        )

    def stop_or_go(self) -> None:
        self.stands = not self.stands

    def _jump(self, event: tk.Event[tk.Canvas]) -> None:
        self.jump(self._seconds * min(1, max(0, event.x / self._wide)))

    def jump(self, to: float) -> None:
        self._number += 1
        self.drawn = 0  # so that one picture is drawn even while it stands still
        self._say(f"{self._number} {min(to, self._seconds - 0.1):.3f}")

    def destroy(self) -> None:
        self.after_cancel(self._next)
        self.after_cancel(self._patience)
        self._end()
        super().destroy()

    def _end(self) -> None:
        """Hanging up as well as killing: what we started may only be the starter of the real program."""
        if (ear := self._projector.stdin) is not None:
            with suppress(OSError):
                ear.close()
        self._projector.kill()
        self._projector.wait()
