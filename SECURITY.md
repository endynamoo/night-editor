# Security

## What Night Editor promises

1. **No change without a yes.** A yes is a press on "Yes" in the window, for this proof and this question. A crash, a timeout, a missing screen
   or an answer that does not fit is a no.
2. **What was shown is what is sent.** The window and the request are made from the same object, and a change that could not be shown is refused.
   Characters nobody can see and long gaps are written out. "Yes" does not work before every change was on the screen, whole.
3. **Only your channel, and never a deletion.** All requests go through one list (`_READS`, `_READS_WITH_WRITE`, `_WRITES` in `youtube.py`).
4. **No permission leaves the server.** Not in a tool's answer, not in an error, not in the log.
5. **No setting turns the question off.** The settings file knows two numbers, and refuses to start with anything else in it.
6. **No nagging.** One question at a time, for all sessions together. What you said no to is not asked again on the same day, however it is explained,
   and the questions of a day have a limit.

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
- **Against every link.** New web addresses, e-mail addresses and @names are called out, with an alarm for names that can deceive. Hashtags are not.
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
      "Read(**/client_secret*.json)",
      "Read(**/night-editor/**)",
      "Edit(**/night-editor/**)"
    ]
  }
}
```

These rules look at the text of a command. They stop the obvious ways, not a determined one. For more, run your AI under another user account or in
a container, and Night Editor under yours.

If you only want your AI to read, do not run `login --write`. There is then nothing on the computer that could change your channel. Your AI cannot
read comments then: YouTube has no permission for that alone.

`uv tool install` takes the newest versions of the libraries. For exactly those this was tested with, clone the repository and use `uv sync --locked`:
`uv.lock` has their hashes.

## If the log is broken

Nothing is changed any more until it is whole again. `night-editor log` names the line. If it is the last one, and only half there, the computer went off
while it was written: take that one line out. Otherwise find out who wrote in it. The file lies in the folder that `night-editor status` names.

## Taking it back

`night-editor logout`, then remove the app at <https://myaccount.google.com/permissions>.

## Reviews

The first version was reviewed before it was published, by an AI that got the code and not the author's opinion of it. It found nine holes, among them a
way to answer "Yes" without a window. They are closed, and each attack is a test now (`grep -rn "review" tests`).

## Reporting

Please use GitHub's private "Report a vulnerability" on the Security tab, not a public issue.
