# Wall off what you do not need

*A research note, December 24, 2026. The code is MIT, like everything here: copy it.*

A program that uses a library carries all of that library, not only the part it calls. Night Editor cuts pictures with Pillow and draws a video preview with
FFmpeg. It needs three picture formats and a handful of video formats. It got 43 and about 300. Each of the others is code that a crafted file may
reach, and that nobody here ever wanted.

Updating is the first answer to a known hole. This note is about the time before there is an update, and about the holes nobody knows yet: **make the
part you do not need unreachable, today, and have a test hold it to that.**

## The case that started it

On December 22, 2026, [CVE-2026-137940](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) was published for Pillow up to 13.0.0, the newest version there
was: a crafted picture can stop a program that uses one certain part of it. Two days later there was no fixed version yet.

We do not use that part, and pictures of the kind it takes are refused. So we were not affected. But "we do not use it" is a sentence about today's
code, in a project whose code changes every day. So we took the part out of reach. We tried the published example on Windows and on Linux: without the wall
the program dies, with it there is an ordinary `ModuleNotFoundError`.

## Four walls

**1. A module that cannot be imported.** Python looks into `sys.modules` first, and `None` there means "there is no such module". That is
[documented](https://docs.python.org/3/reference/import.html#the-module-cache). It holds for your code and for every library in the same program, and it
costs nothing you could measure.

```python
# At the very top of your package's __init__.py, before anything imports the library.
import sys

for name in ("PIL.ImageMath", "PIL._imagingmath"):
    sys.modules[name] = None
```

**2. A list of formats that may be read.** Most libraries for files guess the format from the content, so a file called `photo.png` can wake any reader they
have. Say which ones you mean. [Pillow](https://pillow.readthedocs.io/en/stable/reference/Image.html#PIL.Image.open) has a parameter for it:

```python
Image.open(file, formats=("PNG", "JPEG", "WEBP"))
```

**3. A list of decoders.** With FFmpeg, name the container yourself and look at the decoder before the first picture is decoded. Here with
[PyAV](https://pyav.org):

```python
WANTED = {"h264", "hevc"}  # yours

with (
    open(path, "rb") as file,
    av.open(file, "r", format="mov") as film,
):  # an open file, not a name: it cannot lead to another
    stream = film.streams.video[0]
    if stream.codec_context.name not in WANTED:
        raise ValueError("a format we do not read")
```

If you build FFmpeg yourself, leave the rest out altogether: `--disable-everything`, then enable what you need.

Is rarely used code really where the holes are? [FFmpeg's own list](https://ffmpeg.org/security.html) named nine for 2026 when we looked. Six were in video
decoders, and five of these in formats most programs never meet, such as MagicYUV, RASC or RSCC. Nine is a small number, and we counted only one library.

**4. A list of what may be asked of others.** The same idea for the network: each request Night Editor makes with its user's permission goes through one
short list in [`youtube.py`](../src/night_editor/youtube.py). Deleting is not on it, so no mistake and no misled AI can do it.

## The test is half of the wall

A wall nobody checks is gone after the next tidy-up. Test it in a program of its own, started the way yours is, because in the test program somebody may
have loaded the part before:

```python
TRY = """
import your_package
try:
    import PIL.ImageMath
except ImportError:
    raise SystemExit(0)
raise SystemExit("it can be loaded")
"""


def test_what_is_walled_off_cannot_be_loaded():
    assert subprocess.run([sys.executable, "-c", TRY]).returncode == 0
```

Then take the wall down on purpose, once, and see the test fail. If it does not, it tests something else. (That happened to us: a test kept passing with
the wall gone, because it had started the installed program and not the changed one.)

## What it does not do

- **It is no sandbox.** Code that already runs in your program can undo it in one line. It keeps crafted *files* from reaching code, not crafted *code*.
- **It has to come first.** Whoever imported the module before still has it, and it goes on working for them.
- **One name may not be enough.** Many Python modules only pass the work on to a compiled one with a name of its own. Wall off both.
- **It says nothing about the parts you do use.** Those need updates, and if they read files from strangers, a program of their own that has nothing to
  give away.
- **An old version may come in by a side door.** The same library can be newer or older on another version of Python. We dropped the oldest Python for that
  reason while writing this.
- **Scanners do not see it.** They go by version numbers and will still report the hole. Write down why you are not affected, and update when you can.
- **Something may need it after all.** A library may import the part in a corner you did not test. Python then fails loudly, which is what you want to find
  out in a test and not from a user.

## Do it in your project

1. Run `pip-audit` (or what your language has). For each hole: do you call that part at all?
2. For each library that reads files from outside: how many formats does it read, and how many do you need? Give it the list.
3. Look at what is really installed, on each system and each version of the language you support, and not only on yours.
4. Wall off what is left over and has a hole, or a past.
5. Write a test. Take the wall down once and watch it fail.
6. **Ship first, write about it afterwards.** Say what you did, and leave out what is still open and how to attack it.
7. When the fixed version is out, update. Keep the wall: you did not need that part before either.

## Measured with

Pillow 13.0.0 (43 formats after `Image.init()`) and PyAV 19.1.0 (295 video decoders on Windows, 304 on Linux), on Windows 11 and Ubuntu 24.04.

Found a mistake, or a better wall? Please open an issue. If you found a way through one of ours, please use the private way in
[SECURITY.md](../SECURITY.md).
