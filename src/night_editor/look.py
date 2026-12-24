"""How the window looks: two editions of the same paper, by day and by night, as the system is set."""

from __future__ import annotations

import contextlib
import ctypes
import subprocess
import sys
from dataclasses import dataclass
from typing import Final


@dataclass(frozen=True, slots=True)
class Edition:
    name: str
    paper: str  # the window
    sheet: str  # what the texts stand on
    ink: str
    soft: str  # what is only said beside
    rule: str
    gone_line: str
    gone_word: str
    new_line: str
    new_word: str
    alert: str
    alert_sheet: str
    lamp: str  # the one colour of its own
    chip: str


DAY: Final = Edition(
    name="Morning Edition",
    paper="#f3eee2",
    sheet="#fffdf8",
    ink="#1c1a16",
    soft="#736c5e",
    rule="#d9d1bf",
    gone_line="#fbeae6",
    gone_word="#f1b9ae",
    new_line="#eaf4e8",
    new_word="#aedcac",
    alert="#8f2415",
    alert_sheet="#fbe6de",
    lamp="#a8741a",
    chip="#ebe4d4",
)
NIGHT: Final = Edition(
    name="Night Edition",
    paper="#15171b",
    sheet="#1d2026",
    ink="#ece6d9",
    soft="#98938a",
    rule="#343840",
    gone_line="#33201f",
    gone_word="#7e342c",
    new_line="#1b2c21",
    new_word="#2c6a40",
    alert="#ffb09c",
    alert_sheet="#38221e",
    lamp="#e2b45a",
    chip="#2b2f37",
)


def system_is_dark() -> bool:
    """What the user has chosen for all programs; light where nobody says."""
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        if sys.platform == "win32":
            import winreg  # noqa: PLC0415

            path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
                return bool(winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0)
        ask = (
            ["/usr/bin/defaults", "read", "-g", "AppleInterfaceStyle"]
            if sys.platform == "darwin"
            else ["/usr/bin/gsettings", "get", "org.gnome.desktop.interface", "color-scheme"]
        )
        said = subprocess.run(ask, capture_output=True, text=True, timeout=2, check=False).stdout
        return "dark" in said.lower()
    return False


def sharp() -> None:
    """Without this Windows draws the window small and blows it up on a screen with a high resolution."""
    if sys.platform == "win32":
        with contextlib.suppress(OSError, AttributeError):
            ctypes.windll.shcore.SetProcessDpiAwareness(1)


def dark_title_bar(window_id: int) -> None:
    if sys.platform == "win32":
        with contextlib.suppress(OSError, AttributeError):
            on = ctypes.c_int(1)
            frame = ctypes.windll.user32.GetParent(window_id)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(frame, 20, ctypes.byref(on), ctypes.sizeof(on))
