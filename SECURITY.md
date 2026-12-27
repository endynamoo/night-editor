# Security

## What Night Editor promises

1. **No change without a yes.** A yes is a press on "Yes" in the window, for this proof and this question. A crash, a timeout, a missing screen
   or an answer that does not fit is a no.
2. **What was shown is what is sent.** The window and the request are made from the same object, and a change that could not be shown is refused.
   Hidden characters we know of and long gaps are written out. "Yes" does not work before every change was on the screen, whole.
3. **Only your channel, and never a deletion.** Every request that carries your permission goes through one list (`_READS`, `_READS_WITH_WRITE`, `_WRITES` in
   `youtube.py`). Pictures of your videos are fetched without it, and only from the place where YouTube shows them.
4. **No permission leaves the server.** Not in a tool's answer, not in an error, not in the log. After `night-editor logout` a running server cannot use
   it any more either.
5. **No setting turns the question off.** The settings file knows two numbers, and refuses to start with anything else in it.
6. **No nagging.** One question at a time, for all sessions together. The words you said no to are not asked again on the same day, however they are
   explained. With other words they can be, and so the questions of a day have a limit. After "Needs no answer" that comment is not asked about again that
   day, with any words.

7. **Nothing goes public by the way.** An upload is private in any case. Who may see a video is a question of its own, and it says so in red.
8. **The file that is asked about is the file that is sent.** A video's fingerprint is taken before the question, compared before the preview begins, and
   compared again before the last piece leaves. Without that piece there is no video. Of a picture not the file is sent, but what was drawn anew from it: no place, no name, nothing behind the last pixel.
9. **Only pictures and videos leave this computer.** Files are looked at inside and not only by their name, and a path that names another computer is refused.
   (A drive you have connected yourself is one of yours.)

If you find a way round one of these, please report it.

## What it does not promise

- **Against programs that run as you.** The permissions lie in your system's store (Credential Manager, Keychain, Secret Service). Other programs
  of yours can ask that store as well, and could change Night Editor's own files. That includes an AI with a shell.
- **Against whoever writes your MCP settings.** The program that starts a server chooses its command and its environment. Night Editor ignores the
  variables we know to be dangerous (proxies, certificates, start files for its window), but `PYTHONPATH` works before any of our code does.
- **Against an AI that moves your mouse.** If you let an AI control your screen ("computer use"), it can press "Yes" like you do. Do not combine the
  two.
- **Against YouTube's permissions.** Google has no "may change, may never delete". Someone who steals the write permission can delete. Night
  Editor itself has no code for it.
- **Against somebody who rewrites the log.** Each line carries the hash of the one before. That finds accidents and careless edits. Who can write the
  file can also compute the whole chain anew, or cut it off. If you need more, keep the last hash that `night-editor log` prints somewhere else.
- **Against every hidden character.** What is drawn is up to the font. We write out what Unicode calls invisible, what Windows' own font draws as nothing (we
  looked at 30,000 characters), and accents piled on one letter. Another font can have other gaps. One mark is let through on purpose: U+FE0F, which
  keyboards put behind a symbol to make it an emoji. A long row of emoji could carry a few letters that way. Changed words are coloured in any case; what is new as a
  whole, like a comment or an upload, is not.
- **Against letters that look alike.** A Cyrillic "а" in a changed word is coloured like any change, but only in a link's name does it raise an alarm.
- **Against every link.** Most new web addresses, e-mail addresses and @names are called out. The alarm is for names with other than Latin letters, names in
  code or in numbers, and an @ in front of the real one. `youtube.com.evil.example` is called out like any new link, without an alarm. Hashtags are not.
- **For what is written under your videos.** A comment is public the moment it is sent, and Night Editor cannot delete it. You can, on YouTube. Google has
  one permission for changing videos and for writing comments: who has allowed the one before version 0.3.0 has allowed the other. Both ask you first.
- **That your AI shows you every comment.** It can put one away (`comment_done`), and a viewer could try to talk it into that. Nothing is lost: it stands
  in the log, and `comments` with `everything` shows all of them. The file with what is dealt with (`letters.db`) has ids, times and hashes, no text and no
  name. `night-editor logout` deletes it.
- **For everything after an undo.** It brings back title, description, tags, picture, category and visibility, a schedule only while its time has not passed. A spoken language that YouTube had to be told
  stays. A picture that YouTube had picked comes back as one of your own, in the size YouTube shows. What was public may have been seen.
- **For what a video says of itself.** A video file is sent as it is, with all that its maker wrote into it. The window tells you
  if it says where it was filmed in one of the usual ways. There are others, and YouTube gets all of it.
- **For the preview.** It is small and has no sound: that is what "Play" is for. A file made for it might play differently here and at YouTube; we refuse files
  with a second film or another format in front, and draw what stands on the screen at each moment. An upload is private, so look at it there before you
  publish it. The program that draws is a separate one without a permission or an answer to give, but it runs as you, and pictures are even read by the
  server itself. Do not let your AI use files from people you do not trust.
- **For small things in a large picture.** The window shows a picture smaller than it is.
- **Against a tired yes.** It can make you look. It cannot make you read.

## Moving the line

In Claude Code, deny the ways round it in `~/.claude/settings.json`:

```json
{
  "permissions": {
    "deny": [
      "Bash(*night-editor login*)",
      "Bash(*keyring*)",
      "PowerShell(*night-editor login*)",
      "PowerShell(*keyring*)",
      "Read(~/**/client_secret*.json)",
      "Read(~/AppData/Local/night-editor/**)",
      "Edit(~/AppData/Local/night-editor/**)"
    ]
  }
}
```

The folder is the one `night-editor status` names; this is the one on Windows. On macOS it is `~/Library/Application Support/night-editor`, on Linux
`~/.local/share/night-editor` and `~/.config/night-editor`. The `~/` matters: a rule without it only holds in the folder Claude Code was started in.

These rules look at the text of a command. They stop the obvious ways, not a determined one. For more, run your AI under another user account or in
a container, and Night Editor under yours.

If you only want your AI to read, do not run `login --write`. There is then nothing on the computer that could change your channel. Your AI cannot
read comments then: YouTube has no permission for that alone.

A part of a library that has a known hole and that we do not need is walled off: it cannot be loaded (`WALLED_OFF` in `__init__.py`). At the moment that is
one part of Pillow, for CVE-2026-137940. The preview reads only the few kinds of video that cameras, phones and OBS write. Why and how, for your own project:
[docs/WALLS.md](docs/WALLS.md). A scanner that goes by version numbers still reports it, until there is a new version.

`uv tool install` takes the newest versions of the libraries. For exactly those this was tested with, clone the repository and use `uv sync --locked`:
`uv.lock` has their hashes.

## If the log is broken

Nothing is changed any more until it is whole again. `night-editor log` names the line. If it is the last one, and only half there, the computer went off
while it was written: take that one line out. Otherwise find out who wrote in it. The file lies in the folder that `night-editor status` names.

## Taking it back

`night-editor logout`, then remove the app at <https://myaccount.google.com/permissions>.

## Reviews

The first version was reviewed twice before it was published, both times by an AI that had not written it.

- The first review found nine holes, among them a way to answer "Yes" without a window.
- The second attacked those fixes and looked for more. It found no way to change a video without a "Yes", and none to a permission. But text could still be
  hidden, an alarm could carry the attacker's own words, one call could hold up all sessions, and a change could be logged as not made although it was.

The fixes of the second round were looked at once more, which brought up four small things.

Version 0.2.0 (pictures, uploads, visibility, categories) had a review of its own. Again there was no way to change anything without a "Yes", to go public
without the red line, or to a permission. But a video made for it could show one film in the window and be another, an upload could be logged as not made
although the video was there, and a "No" could be asked again with a space more.

Version 0.4.0 (which comments are dealt with) had one as well. No way was found to change anything without a "Yes". But a "Yes" or a "Needs no answer" to one
viewer could hide the question of another, and a comment written while the window was open could get lost. A second round found rarer ways to the same.

What was found is closed, but for the emoji mark named above, and the attacks are tests now (`grep -rn "review" tests`).

## Reporting

Please use GitHub's private "Report a vulnerability" on the Security tab, not a public issue.
