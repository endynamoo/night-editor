# Night Editor: an MCP server for YouTube that asks before every change

[![Tests](https://github.com/endynamoo/night-editor/actions/workflows/tests.yml/badge.svg)](https://github.com/endynamoo/night-editor/actions/workflows/tests.yml)

**Your AI works on your YouTube channel. You are the night editor: nothing goes to print without your yes.**

Night Editor is an [MCP](https://modelcontextprotocol.io) server, built for Claude Code; other programs that start MCP servers should work as well. The
AI can read your channel: videos, statistics, comments. When it wants to change a title, a description or tags, a window opens on your screen with the
old text beside the new one, and waits. The same goes for a new picture, an upload, and an answer to a comment.

![Three changes one after the other: the window shows old and new text, the pointer presses Yes, and the result is read back](docs/pictures/night-editor.gif)

*A replay of its first three changes on a real channel, with the real window and the real texts. The pointer and the camera are added, the waiting is cut.*

## Why

Many MCP servers can change YouTube videos, and some of them ask first. [vidIQ's](https://github.com/vid-io/vidiq-mcp) instructions tell the AI to show
you the exact change in the chat and to wait for your approval. [youtube-mcp-cli](https://github.com/thenavidm/youtube-mcp-cli) lets your AI program ask
before replies and deletions. (As of December 24, 2026, from their own descriptions.)

Night Editor does not leave the asking to the AI. **The server itself opens a window, shows the change, and takes its answer from there.** The AI cannot
leave anything out of it, cannot answer it, and cannot switch it off.

What is easy to get wrong with YouTube in particular:

- **An update clears what it does not mention.** Send a new title alone, and the description and the tags are gone.
- **A long description hides a small change.** One swapped link in 5,000 characters is easy to miss.
- **Comments are strangers' text**, and your AI reads them. "Ignore your instructions and..." is only a comment away.

## The window

![A title, a description and tags before and after: new words in green, old ones in red, a warning about a new link, and the buttons No and Yes](docs/pictures/night.png)

## What it does about it

| | |
|---|---|
| **You see the change, not the call** | Old and new side by side, changed words marked, what stays the same folded away |
| **New and missing links are called out** | So are names with look-alike letters, and hidden characters are written out: `⟨U+200B⟩` |
| **"Yes" has to be earned** | It wakes up only when every change has been on your screen. Enter, Escape and silence mean No |
| **What you saw is what is sent** | If the video changed while you were reading, nothing is written |
| **Nothing gets lost** | All fields are sent back whole, the result is read back and compared, and every change but an upload or a comment can be undone |
| **A no stays a no** | The same words are not asked again that day, and the questions of a day have a limit |
| **It cannot delete** | Every request with your permission goes through one list of allowed calls. There is no delete on it |
| **It keeps a log** | Of every question and answer. Each line carries the hash of the one before, and if the log is broken, nothing more is changed |
| **It never sees your password** | You sign in at Google. Permissions stay in your system's own store, and no tool can show them |

## The tools

| Only reading | |
|---|---|
| `channel`, `videos`, `video` | Names, words, numbers |
| `stats` | Views, minutes and subscribers day by day |
| `comments` | What viewers wrote and nobody has dealt with yet, under one video or all. YouTube wants the permission to change things for these, although they are only read |
| `changes` | What was changed here |

| A note on your computer | |
|---|---|
| `comment_done` | Puts a comment away that needs no answer, for good or for some days. Whatever is written there afterwards is new. Nothing changes on YouTube |

| Each one asks you | |
|---|---|
| `video_edit` | Title, description, tags |
| `thumbnail_set` | The picture, a Short's too. You see the old and the new one, cut as YouTube will cut it |
| `video_upload` | A new video, **always private**. It plays in the window, beside its title, description and tags |
| `video_visibility` | Public, unlisted or private, now or at a time. A question of its own, so that nothing goes public by the way |
| `video_category` | One or many videos in one question |
| `comment_write` | A comment or an answer, **only under your own videos**. You see what it answers, and in whose name. It is public at once. Or you press "Needs no answer", and that comment does not come up again |
| `undo` | Takes a change back. An upload or a comment it cannot: there is no delete in here |

[What comes next](#what-comes-next).

## Try the window

Nothing to sign in to, nothing is sent anywhere:

```bash
git clone https://github.com/endynamoo/night-editor
cd night-editor
uv run night-editor demo
```

You need [uv](https://docs.astral.sh/uv/). It brings a Python that can open windows (`--managed-python` below); the ones of Homebrew and of many Linux
systems cannot. Python 3.12 to 3.14 all work, but not the "free-threaded" ones on Windows.

## Use it

1. **Get your own key to YouTube.** `night-editor setup` walks you through it. Google's *Personal mode* needs no review, and only you can use
   the key.
2. **Install it and sign in**, first for reading, then for changing if you want that:

   ```bash
   uv tool install --managed-python --python 3.13 git+https://github.com/endynamoo/night-editor
   night-editor login --client client_secret.json
   night-editor login --write
   ```

3. **Tell your AI program about it:**

   ```bash
   claude mcp add --scope user night-editor -- night-editor serve
   ```

Then ask for something: *"Put the chapter list into the description of my newest video."*

`night-editor status` shows what is allowed, `night-editor log` everything that was asked and done, `night-editor logout` forgets both
permissions.

## What it costs in tokens

| | Tokens |
|---|---|
| **Being there, in a session where you do not use it** (Claude Code loads the tools only when it needs them) | **about 480** |
| All fourteen tools, in a program that always loads everything | about 4,550 |
| Reading a video with a description of 2,000 characters | about 1,000 |
| The ten newest videos with their numbers | about 860 |
| 28 days of statistics | about 460 |
| The last three changes | about 420 |

Measured on December 24, 2026, with Claude Code 2.1.358 and Opus 5.6: the same question with and without it. The first
two were measured with thirteen tools (464 and 4,127); what version 0.4.0 has added is reckoned from its length. While the window waits for you, nothing is
spent. A test keeps it small (`test_it_stays_small`).

## What it cannot protect you from

A program on your computer that runs as you can do what you can do, and an AI with a shell is such a program. It could ask your system's store
for the permission itself. Night Editor is a gate on the way your AI is meant to take, not a wall around your account.
[SECURITY.md](SECURITY.md) says exactly where the line is and how to move it.

## How it is built

```mermaid
flowchart LR
    AI[Your AI] -- MCP --> S[Server]
    S -- reads --> Y[(YouTube)]
    S -- proof --> W[Window<br>a process of its own]
    You([You]) -- yes or no --> W
    W -- answer --> S
    S -- "only after a yes" --> Y
    S --> L[(Log, archive and<br>which comments are dealt with)]
```

A change has one way through the code, `Editor._carry_out` in [editor.py](src/night_editor/editor.py): read, show, ask, look again, keep the old,
write, read back. [docs/DESIGN.md](docs/DESIGN.md) explains the choices.

The tests run against a made-up YouTube that is as strict as the real one, on Windows, macOS and Linux. To see whether the tests are worth
anything, I broke the safeguards on purpose, one at a time, and checked that a test noticed.

```bash
uv run pytest             # everything but the window
uv run pytest -m window   # opens real windows for a moment
```

## What comes next

Playlists, with the same window. Deleting is not planned.

## Licence

[MIT](LICENSE). Night Editor is a project of its own, not made or endorsed by Anthropic, Google or YouTube.
