# Design

## One way for every change

`Editor._change` is the only code that writes. In this order:

1. **Read** the video as it is now.
2. **Make the proof** from the old and the new text. Nothing changes, or YouTube would refuse it? Then nobody is asked.
3. **Ask.** The log gets "asked" before the window opens, so a question that never ended is visible too.
4. **Look again.** Is the video still what was shown? Somebody may have edited it on their phone.
5. **Keep the old text** in the archive, on the disk, before anything is sent.
6. **Write**, with the version YouTube gave us (`If-Match`). That closes the gap between step 4 and now.
7. **Read back and compare.** If the result is not what was approved, the AI is told to say so.

Step 7 earned its place on the first real change: the video had no spoken language, and YouTube had filled in "en-US" without a word. Now Night Editor names
one itself, the language of the title, and shows it in the window like any other change.

## The window is a program of its own

tkinter wants the main thread, which belongs to the server. More important: whatever goes wrong with a window (no screen, a crash, a kill) is then
simply "not a yes". The server starts it with `python -P`, outside the project folder and without `PYTHON*` variables. An MCP server runs in the
folder your AI works in, and a `tkinter.py` lying there must not become the window that asks.

The answer has to repeat a random token and the fingerprint of the proof, and the program has to end cleanly.

## "Yes" sleeps

For 1.2 seconds after opening, because windows jump up under clicks. And until each change has been on the screen: `_note_changes` lists where the
changes are, `_look_around` strikes off what is visible. An early version looked once before the list was written, found it empty and took that for
"all seen". The list is `None` until it exists now, and `tests/test_window.py` presses "Yes" too early in several ways.

## Two permissions

Reading and writing are two sign-ins with two tokens. The one for reading is never used to write, and a computer that only reads holds nothing
that could.

## Text by strangers

Comments go to the AI with a note that they are data. That helps, and it is not a safeguard. The safeguard is that a comment cannot press "Yes".

## Things left out

- **A general gate for any MCP server.** Those exist. They cannot show what a call does to a video, only the call.
- **"Always allow".** It is what one clicks on the third day, and then there is no gate.
- **A web page instead of a window.** It would need a port, and anything on the computer can talk to a port.
