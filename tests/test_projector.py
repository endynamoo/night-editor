"""The program that draws a video for the window."""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from night_editor.projector import HEAD
from tests.fakes import mp4, real_film


class Projector:
    def __init__(self, file: Path, size: tuple[int, int]) -> None:
        self.long = HEAD.size + size[0] * size[1] * 3
        command = [sys.executable, "-I", "-m", "night_editor.projector"]
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.say(json.dumps({"file": str(file), "width": size[0], "height": size[1]}))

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


def test_the_window_itself_never_has_the_code_that_reads_videos() -> None:
    code = "import sys, night_editor.window, night_editor.server; print('av' in sys.modules)"
    said = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True).stdout
    assert said.strip() == "False"


def test_it_ends_when_nobody_looks_any_more(tmp_path: Path, running: list[Projector]) -> None:
    running.append(p := Projector(real_film(tmp_path / "x.mp4"), (160, 90)))
    assert p.picture()
    assert p.process.stdout
    p.process.stdout.close()
    assert p.process.wait(20) == 1
    p.process.stdout = None
