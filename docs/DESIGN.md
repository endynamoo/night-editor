# Design

## One way for every change

`Editor._carry_out` is the only way to the code that writes. In this order:

1. **Read** the video as it is now.
2. **Make the proof** from the old and the new text. Nothing changes, or YouTube would refuse it? Then nobody is asked.
3. **Ask.** The log gets "asked" before the window opens, so a question that never ended is visible too.
4. **Look again.** Is the video still what was shown? Somebody may have edited it on their phone.
5. **Keep the old text** in the archive, on the disk, before anything is sent.
6. **Write**, with the version YouTube gave us (`If-Match`). That closes the gap between step 4 and now.
   Pictures, uploads and comments have no such version, so there a moment stays open.
7. **Read back and compare.** If the result is not what was approved, the AI is told to say so.

A refusal by YouTube is sure. No answer is not: the change may be there all the same. So then we look several times, and if the new text does not show up,
the log says "perhaps written". Such a change counts for the day and can be undone, like one whose end is missing because the computer went off.

Step 7 earned its place on the first real change: the video had no spoken language, and YouTube had filled in "en-US" without a word. Now Night Editor names
one itself, the language of the title, and shows it in the window like any other change.

## The window is a program of its own

tkinter wants the main thread, which belongs to the server. More important: whatever goes wrong with a window (no screen, a crash, a kill) is then
simply "not a yes". The server starts it with `python -I`, outside the project folder, with a short list of variables. An MCP server runs in the folder
your AI works in, and a `tkinter.py` lying there must not become the window that asks. Nor may a `.Tk.py` in the home folder: tkinter runs that by itself
unless Python is told to ignore its surroundings. A reviewer used it to say "Yes" without any window.

The answer has to repeat a random token and the fingerprint of the proof, and the program has to end cleanly.

## "Yes" sleeps

For 1.2 seconds after opening nothing is an answer, because windows jump up under clicks and keys. A "No" sleeps as well: it lasts for the day, and one
typed into another window should not. And "Yes" sleeps until each change has been on the screen: `_note_changes` collects the changed characters, and
`_look_around` strikes off those whose lines stand there whole. An early version looked once before the list was written, found it empty and took that for
"all seen". The list is `None` until it exists now, and `tests/test_window.py` presses "Yes" too early in several ways.

## One question at a time

`Editor._turn` holds a lock from the first look to the last, across all sessions of a user. Without it, 25 calls at once all pass the checks before any of
them has left a trace in the log, and "not asked again after a no" is worth nothing. Whoever holds the turn makes all others wait, so everything that can take
long is refused or bounded before. And only eight calls may wait at once: each takes a thread, and without one left nobody could read.

## The video in the window

A separate program (`projector.py`) reads the file and hands over nothing but coloured points: number, time, and as many bytes as the picture has points
times three. Files like these are what decoders are attacked with, so the window, which can say "Yes", never loads one; a test holds it to that. The format
is given and the decoder gets an open file instead of a name, so nothing in a file can make it open another.

## What is not needed is not there

Whole parts of our libraries are walled off. Why, and how to do it elsewhere, is a note of its own: [WALLS.md](WALLS.md).

## What the first real changes taught

Each of these was found on a real channel, not by a test, and is a test now:

- YouTube fills in a spoken language when none is named. We name it, and the window shows it.
- Of a Short's picture it shows only the middle. We cut it ourselves, before the question.
- For two hours after a change, the plain address of a picture still gives the old one. We ask with a new suffix each time.
- It sorts the tags. Their order is no deviation.

## Two permissions

Reading and writing are two sign-ins with two tokens. The one for reading is never used to write, and a computer that only reads holds nothing
that could.

## Text by strangers

Comments go to the AI with a note that they are data. That helps, and it is not a safeguard. The safeguard is that a comment cannot press "Yes".

## Answers to strangers

An answer goes out in your name, and everybody can read it. So the window shows what it answers, in whose name, and every link in it. Four things are
decided by the program and not by the AI:

- **Only under your own videos.** The thread is looked up at YouTube, and it has to belong to a video of yours. A program that writes under other people's
  videos is a spam program with good manners.
- **The question must still be the question.** YouTube lets people rewrite a comment. If that happens while you are reading your "Yes, very much!", it is not
  sent. What they do afterwards nobody can prevent.
- **All of the question.** "Do you like cats?", twelve empty lines, and then something else: "Yes" sleeps until the comment has been read to its end as well,
  and empty lines are written out as one that says how many there are.
- **Not twice.** What Night Editor has sent, or perhaps sent, it does not send there again: its own log knows, also while YouTube does not show the comment
  yet. What you have written yourself it finds among all answers of that thread, or among the newest hundred comments of the video.
- **In the name that is shown.** Reading and writing are two sign-ins, and somebody with two channels can choose another one each time. For a video YouTube
  would refuse that. A comment it would take, from the wrong channel. So both are asked who they are, before the question and after it.
- **One window for each.** Twenty answers in one window would not be read.

YouTube has no way for a program to pin a comment. You do that yourself, on the page the tool gives back.

## Which comments are dealt with

At first a comment was "waiting" when the last word in its thread was not the channel's. But conversations end with the other one's "thanks", so the same
five threads came up every morning, and the AI offered answers to all of them. YouTube cannot tell that they are done, so Night Editor has to remember it.

`letters.py` keeps one row for each comment and one for each thread. A comment is *open* until something settles it:

- **You answer by hand.** Whoever writes in a thread has read what stood there, so a new word of yours settles all before it.
- **You say Yes to an answer here.** That settles the one comment that stood in the window, and no other: somebody may have written while it was open. So the
  answer is noted before it goes out, and is not taken for one by hand, whoever looks in that moment and however late YouTube lists it.
- **You press "Needs no answer"**, or the AI puts it away with `comment_done`. That one needs no window: it changes nothing on YouTube, it is in the log, and
  whatever is written in that thread afterwards is new.

It is open again if it is rewritten (we notice by a hash), or if you delete your answer. What was never shown cannot be put away.

To find a new question in an old thread, all threads are looked through, a hundred with each request, up to a thousand. YouTube sends at most five answers
along with each. The others are fetched when their number has changed or something in the thread is open, and otherwise once a week.

**It is a memory and not a safeguard.** Nothing that protects the channel asks it. If the file is lost, broken or from another version, every comment is new
again, and every answer opens its window as always. That is why a broken file is simply put aside, while a broken log stops all changes. When in doubt, a
comment is shown once too often.

**Hardly anything is in it.** Ids, times, hashes, and what became of each. YouTube's policies let a program keep what it got from there for 30 days, then it
has to be looked up again or go. `recall` deletes what was not, and so that it cannot be read out of the file any more. After a pause longer than that,
what had been shown before is not brought up as new. The log does not name comments, only how many were put away.

Two sessions share the file. What the other one has written since the memory was read stays as it is, and the thread is looked at again.

A like of yours is shown to the AI. Whether you have given a comment a heart, no program can see.

## Things left out

- **A general gate for any MCP server.** Those exist. They see the call, not what it does to a video.
- **Asking in the chat.** It is simpler, and some servers do it. But then the AI says what it is about to do and reports what you answered. After a misleading
  comment, both are what cannot be trusted.
- **"Always allow".** It is what one clicks on the third day, and then there is no gate.
- **A web page instead of a window.** It would need a port, and anything on the computer can talk to a port.
