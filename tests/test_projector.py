"""The program that draws a video for the window."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from night_editor.film import look_at
from night_editor.projector import HEAD, PICTURES
from tests.fakes import mp4, real_film, with_a_cover


class Projector:
    def __init__(self, file: Path, size: tuple[int, int], digest: str = "") -> None:
        self.long = HEAD.size + size[0] * size[1] * 3
        command = [sys.executable, "-I", "-m", "night_editor.projector"]
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        digest = digest or hashlib.sha256(file.read_bytes()).hexdigest()
        self.say(json.dumps({"file": str(file), "sha256": digest, "width": size[0], "height": size[1]}))

    def say(self, line: str) -> None:
        assert self.process.stdin
        self.process.stdin.write(line.encode() + b"\n")
        self.process.stdin.flush()

    def picture(self) -> tuple[int, float, tuple[int, int, int]] | None:
        assert self.process.stdout
        data = self.process.stdout.read(self.long)
        if len(data) < self.long:
            return None
        number, at = HEAD.unpack_from(data)
        middle = HEAD.size + (self.long - HEAD.size) // 2
        middle -= (middle - HEAD.size) % 3
        red, green, blue = data[middle : middle + 3]
        return number, at, (red, green, blue)


@pytest.fixture
def running() -> Iterator[list[Projector]]:
    all_of_them: list[Projector] = []
    yield all_of_them
    for p in all_of_them:
        p.process.kill()
        p.process.communicate()


def test_it_draws_from_the_beginning_over_and_over(tmp_path: Path, running: list[Projector]) -> None:
    running.append(p := Projector(real_film(tmp_path / "x.mp4"), (160, 90)))
    seen = [picture for _ in range(40) if (picture := p.picture())]
    assert len(seen) == 40, "two seconds have thirty pictures, and then it begins again"
    times = [at for _, at, _ in seen]
    assert times[0] == 0
    assert times[1:5] == sorted(times[1:5])
    assert min(times[30:]) < 0.2
    for _, at, (red, _, blue) in seen:
        if not 0.9 < at < 1.1:
            assert (red > blue) is (at > 1)


def test_it_jumps(tmp_path: Path, running: list[Projector]) -> None:
    running.append(p := Projector(real_film(tmp_path / "x.mp4"), (160, 90)))
    assert p.picture()
    p.say("1 1.5")
    while (picture := p.picture()) and picture[0] == 0:
        pass
    assert picture
    number, at, (red, _, blue) = picture
    assert number == 1
    assert 1.45 < at < 1.6
    assert red > blue


@pytest.mark.parametrize("raw", [b"", b"nothing", mp4(), b"#EXTM3U\nfile:///etc/passwd"])
def test_what_it_cannot_read_ends_quietly(tmp_path: Path, running: list[Projector], raw: bytes) -> None:
    (tmp_path / "x.mp4").write_bytes(raw)
    running.append(p := Projector(tmp_path / "x.mp4", (160, 90)))
    assert p.picture() is None
    assert p.process.wait(20) in {0, 1}


# --- What a review broke (2026-12-24, 0.2.0): the window showed one film, and another would have been uploaded. --------


def test_another_file_than_the_one_looked_at_is_not_drawn(tmp_path: Path, running: list[Projector]) -> None:
    running.append(p := Projector(real_film(tmp_path / "x.mp4"), (160, 90), hashlib.sha256(b"other").hexdigest()))
    assert p.picture() is None


def test_a_cover_is_not_the_film(tmp_path: Path, running: list[Projector]) -> None:
    film = with_a_cover(real_film(tmp_path / "x.mp4"), "white")
    running.append(p := Projector(film, (160, 90)))
    colours = [picture[2] for _ in range(30) if (picture := p.picture())]
    assert len(colours) == 30
    assert not any(min(c) > 200 for c in colours)
    assert colours[0][2] > colours[0][0]
    assert colours[-3][0] > colours[-3][2]


def test_a_picture_that_stands_for_long_is_there_all_the_time(tmp_path: Path, running: list[Projector]) -> None:
    film = real_film(tmp_path / "x.mp4", ("navy", "orange", "green"), stands=(1, 600, 1))
    assert 600 <= look_at(str(film)).seconds <= 603
    running.append(p := Projector(film, (160, 90)))
    for number, to in enumerate((30, 300, 590), start=1):
        p.say(f"{number} {to}")
        while (picture := p.picture()) and picture[0] < number:
            pass
        assert picture
        _, at, (red, green, blue) = picture
        assert abs(at - to) < 1
        assert red > green > blue, "the orange one"
        for n in range(1, 20):
            following = p.picture()
            assert following
            assert following[2] == picture[2], "and it stays"
            assert abs(following[1] - at - n / PICTURES) < 0.01


def test_a_format_nobody_needs_is_not_read(tmp_path: Path, running: list[Projector]) -> None:
    """The library could read it. It is one of some 300 that stay outside."""
    running.append(p := Projector(real_film(tmp_path / "x.mp4", codec="mjpeg"), (160, 90)))
    assert p.picture() is None


def test_the_window_itself_never_has_the_code_that_reads_videos() -> None:
    code = "import sys, night_editor.window, night_editor.server; print('av' in sys.modules)"
    said = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True).stdout
    assert said.strip() == "False"


def test_a_decoder_that_never_comes_back_does_not_outlive_the_window(tmp_path: Path) -> None:
    code = (
        "import sys, os, time, night_editor.projector as p\n"
        "def busy(*_):\n    print('busy', file=sys.stderr, flush=True)\n    while True: time.sleep(0.01)\n    yield\n"
        "p.pictures = lambda *a: busy(*a)\np.main()"
    )
    path = real_film(tmp_path / "x.mp4")
    process = subprocess.Popen([sys.executable, "-I", "-c", code], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert process.stdin
    assert process.stderr
    letter = {"file": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "width": 16, "height": 9}
    process.stdin.write(json.dumps(letter).encode() + b"\n")
    process.stdin.flush()
    assert process.stderr.readline().strip() == b"busy"
    process.stdin.close()
    assert process.wait(10) == 1
    process.stderr.close()


def test_it_ends_when_nobody_looks_any_more(tmp_path: Path, running: list[Projector]) -> None:
    running.append(p := Projector(real_film(tmp_path / "x.mp4"), (160, 90)))
    assert p.picture()
    assert p.process.stdout
    p.process.stdout.close()
    assert p.process.wait(20) == 1
    p.process.stdout = None
