# Changelog

## 0.4.0 (2026-12-27)

- **Comments that are dealt with stay away.** A small database on your computer remembers them, across sessions. `comments` gives only what is new or still
  open, with a little of what stood before it, and counts the rest. Before, a thread that ended in a viewer's "thanks" came up every time, and the AI
  offered answers that nobody needed.
- **"Needs no answer"**, a third button below an answer. "No" still means: not these words. The new one means: no words at all, and the comment is put away.
- `comment_done` lets the AI put a mere "thanks" away without a window, or bring it up again some days later. Nothing changes on YouTube, and it is in the log.
- All threads are looked through, up to a thousand, and not only the newest twenty. So an answer you wrote on your phone is noticed, and so is a new question
  in an old thread.
- The database holds ids, times and what became of each comment, never a text or a name. What was not looked up again for 30 days is deleted, and
  `night-editor logout` deletes all of it. Without the file, or with a broken one, everything works as before.
- Reviewed before publishing; what was found is closed, and the attacks are tests.

## 0.3.1 (2026-12-24)

- **"Yes" could not wake up** beside an upright video with two links in its description: the video was one line too tall, and the window asked to be made
  larger than it could be. The video now takes the room that is left, and if that is not enough, the window takes the whole height of the screen.
- When the time runs out while "Yes" was still asleep, the AI is told so. Before, it could only think that you were away.
- A picture for a new video was refused when YouTube, a minute after the upload, had picked another one of its own in the meantime.
- An upload was called "not as approved" because YouTube shows the tags of a new video only half a minute after the rest. It is given more time now.

## 0.3.0 (2026-12-24)

- **Answers:** `comment_write` writes a comment under one of your own videos, or an answer to one. The window shows what it answers, in whose name it goes out,
  and every link in it. If the comment is rewritten while you read, nothing is sent.
- `comments` reads all videos at once, with the answers, and says who is still waiting for one.
- Two sign-ins for two different channels are noticed before any change: the window could otherwise have named another channel than the one that writes.
- A hint after an upload that got lost no longer offers an undo that does not exist.

## 0.2.2 (2026-12-24)

- A window could stay invisible for ever when two captions took a pixel from each other in turn. Nothing was changed then, but nobody could answer. They
  no longer ask for room, and a window that is not visible after 20 seconds gives up and says so.
- The program that draws the preview ends with the window, whatever a file does to it.

## 0.2.1 (2026-12-24)

- Python 3.12 or newer. The video library that still runs on 3.11 comes with an older FFmpeg.
- A research note on walling off what a program does not need: [docs/WALLS.md](docs/WALLS.md).

## 0.2.0 (2026-12-24)

- **Pictures:** `thumbnail_set`, with the old and the new one side by side.
- **Uploads:** `video_upload`, private in any case. The video moves in the window, with a bar to jump.
- **Visibility:** `video_visibility`, now or at a time.
- **Categories:** `video_category`, for many videos in one question.
- `undo` knows all of these but the upload.
- Reviewed before publishing; what was found is closed, and the attacks are tests.
- A part of Pillow with a known hole (CVE-2026-137940), which nothing here needs, cannot be loaded any more.

## 0.1.1 (2026-12-24)

- Smaller answers: `changes` shows only what differs (418 tokens instead of 3,696 for three changes), `stats` names its columns once, and an edit no longer
  sends the whole video back.
- The install command names a Python version. On a PC with a "free-threaded" Python, uv took that one, and a library for Windows does not support it.
- The README says what it costs in tokens.

## 0.1.0 (2026-12-24)

- Reading: channel, videos, statistics day by day, comments.
- Changing title, description and tags, each time after a yes in the window. Undo.
- The spoken language YouTube would otherwise make up is named and shown.
- A log of every question and answer, chained by hashes, and an archive of every text that was replaced.
- Reviewed twice before publishing. All that was found is closed, and the attacks are tests.
