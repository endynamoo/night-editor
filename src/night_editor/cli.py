"""The commands for the person: signing in and out, looking at the log, and starting the server."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from collections.abc import Callable
from pathlib import Path

from night_editor import __version__
from night_editor.desk import Answer, WindowDesk, can_draw
from night_editor.errors import NightEditorError
from night_editor.ledger import Ledger
from night_editor.proof import Change, Proof
from night_editor.settings import Places, load

SETUP = """\
Night Editor needs a key of your own to YouTube. It takes some minutes, once.

1. Open https://console.cloud.google.com/auth/overview/personal and make a project in Personal mode.
   Only you can use it, and Google asks for no review.
2. Switch on "YouTube Data API v3" and "YouTube Analytics API" in that project (APIs & Services > Library).
3. Make an OAuth client of the type "Desktop app" and download its file, client_secret_....json.
4. night-editor login --client <that file>            lets it read your channel
   night-editor login --write                         lets it change videos and comment, each time after asking you
5. Delete the downloaded file: what is needed of it is now in your system's own store.
6. claude mcp add --scope user night-editor -- night-editor serve

Taking it back: night-editor logout, or https://myaccount.google.com/permissions
"""

NO_WINDOW = """\
this Python cannot open windows (it has no tkinter), so nobody could ever say yes. Install it with one that can:
  uv tool install --force --managed-python --python 3.13 git+https://github.com/endynamoo/night-editor"""

DEMO = Proof(
    question="Change this video?",
    target="Ten Minutes on a Night Train (public, 1,204 views)",
    url="https://www.youtube.com/watch?v=xxxxxxxxxxx",
    changes=(
        Change("Title", "Ten Minutes on a Night Train", "Ten Minutes on a Night Train | No Talking, Real Sound"),
        Change(
            "Description",
            "The last train out of the city, in one take.\n\nRecorded with two small microphones.\n\nMusic: none.",
            "The last train out of the city, in one take.\n\nRecorded with two small microphones: use headphones.\n\n"
            "Chapters:\n0:00 The platform\n1:40 Through the tunnel\n\nMore night walks: https://example.com/nights",
        ),
        Change("Tags", "train\nnight\nambience", "train\nnight\nambience\nno talking"),
    ),
    reason="You asked for chapters and for a title that says there is no talking.",
)


def _setup() -> int:
    print(SETUP)
    return 0


def _serve() -> int:
    # In here: the other commands start faster without them.
    from night_editor.access import Permission, Session, is_signed_in, look  # noqa: PLC0415
    from night_editor.archive import Archive  # noqa: PLC0415
    from night_editor.editor import Editor  # noqa: PLC0415
    from night_editor.letters import Letters  # noqa: PLC0415
    from night_editor.server import build  # noqa: PLC0415
    from night_editor.youtube import YouTube  # noqa: PLC0415

    places = Places.of_this_user()
    settings = load(places.config)
    write = Session(Permission.WRITE) if is_signed_in(Permission.WRITE) else None
    youtube = YouTube(Session(Permission.READ), write, look)
    desk, ledger = WindowDesk(settings.answer_seconds), Ledger(places.ledger)
    archive, letters = Archive(places.archive), Letters(places.letters)
    build(Editor(youtube, desk, ledger, archive, letters, settings.changes_a_day)).run()
    return 0


def _login(client: Path | None, *, write: bool) -> int:
    from night_editor.access import Permission, sign_in  # noqa: PLC0415

    sign_in(Permission.WRITE if write else Permission.READ, client)
    print(
        "Signed in: "
        + ("it may change videos and write comments now, each time after asking you." if write else "it may read now.")
    )
    if client:
        print(f"Its key is in your system's store. You can delete {client}")
    return 0


def _logout() -> int:
    from night_editor.access import Permission, sign_out  # noqa: PLC0415
    from night_editor.letters import Letters, LettersError  # noqa: PLC0415

    gone = [p.value for p in Permission if sign_out(p)]
    trouble = ""
    try:
        if Letters(Places.of_this_user().letters).forget():
            gone.append("which comments were dealt with")
    except LettersError as error:
        trouble = str(error)
    print(f"Forgotten: {', '.join(gone)}" if gone else "There was nothing to forget.")
    print("To take the permission back at Google as well: https://myaccount.google.com/permissions")
    if trouble:
        print(f"But {trouble}. Stop the program that uses it and try again.")
    return 1 if trouble else 0


def _status() -> int:
    from night_editor.access import Permission, is_signed_in  # noqa: PLC0415

    places = Places.of_this_user()
    settings = load(places.config)
    print(f"Night Editor {__version__}, {shutil.which('night-editor') or sys.executable}")
    for permission in Permission:
        print(f"  {permission.value:<8} {'allowed' if is_signed_in(permission) else 'not allowed'}")
    print(f"  window   {'can be opened' if can_draw() else NO_WINDOW}")
    print(f"  limits   {settings.changes_a_day} changes a day, {settings.answer_seconds} seconds to answer")
    print(f"           (yours to change: {places.config})")
    print(f"  today    {Ledger(places.ledger).made_today()} changed")
    print(f"  log      {places.ledger}")
    print(f"  comments {places.letters}")
    print("           (which are dealt with; without this file all are new again)")
    return 0


def _log() -> int:
    ledger = Ledger(Places.of_this_user().ledger)
    for entry in ledger:
        f = entry.fields
        more = " ".join(str(f[k]) for k in ("tool", "video", "answer", "state", "why", "change", "comments") if k in f)
        print(f"{entry.n:>5}  {entry.at}  {entry.event:<16} {more}")
    count, head = ledger.verify()
    print(f"{count} entries, each follows from the one before. The last one: {head[:16]}")
    return 0


def _demo() -> int:
    if not can_draw():
        raise NightEditorError(NO_WINDOW)
    answer = WindowDesk(120).ask(DEMO, lambda: None)
    print(f"You said: {answer.value}. This was only a demo, nothing was sent anywhere.")
    return 1 if answer is Answer.BROKEN else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="night-editor", description="Your AI writes. You are the night editor.")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup", help="how to get your key to YouTube")
    login = commands.add_parser("login", help="allow it to read your channel")
    login.add_argument("--client", type=Path, help="the file from Google Cloud; only for the first sign-in")
    login.add_argument(
        "--write", action="store_true", help="allow it to change videos and write comments, after asking you each time"
    )
    commands.add_parser("logout", help="forget both permissions")
    commands.add_parser("status", help="what is allowed, and today's count")
    commands.add_parser("log", help="everything that was asked and done, checked")
    commands.add_parser("demo", help="shows the window with a made-up change")
    commands.add_parser("serve", help="the MCP server; your AI's program starts it")
    args = parser.parse_args(argv)
    os.environ.pop("SSLKEYLOGFILE", None)  # with it, the keys of our connections would be written into a file
    run: dict[str, Callable[[], int]] = {
        "setup": _setup,
        "login": lambda: _login(args.client, write=args.write),
        "logout": _logout,
        "status": _status,
        "log": _log,
        "demo": _demo,
        "serve": _serve,
    }
    try:
        return run[args.command]()
    except NightEditorError as error:
        print(f"night-editor: {error}", file=sys.stderr)
        return 2
