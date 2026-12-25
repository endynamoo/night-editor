"""A video's picture: drawn anew, shown beside the old one, and sent exactly as it was shown."""

from __future__ import annotations

import base64
import os
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image
from requests import ConnectionError as NoNet

import night_editor
from night_editor import access, picture
from night_editor.desk import Answer
from night_editor.editor import Refused
from night_editor.files import FileError
from night_editor.picture import PictureError, drawn_anew, read, unfolded
from night_editor.proof import Proof
from night_editor.youtube import NoAnswer, Reply, YouTubeError
from tests.conftest import Office
from tests.fakes import FILM, FOREIGN, SECRET, jpeg, nobody_leaves


@pytest.fixture
def file(tmp_path: Path) -> Path:
    path = tmp_path / "new.png"
    Image.new("RGB", (1920, 1080), "orange").save(path)
    return path


def set_it(office: Office, file: Path | str, video: str = FILM, reason: str = "why") -> str:
    return office.editor.set_picture(video, str(file), reason, nobody_leaves).change_id


def test_what_is_shown_is_what_is_kept_and_what_is_sent(office: Office, file: Path) -> None:
    before = office.site.picture
    office.desk.answer = Answer.YES
    change_id = set_it(office, file)

    (shown,) = office.desk.asked[0].pictures
    assert base64.b64decode(shown.before) == before
    assert [base64.b64decode(shown.after)] == office.site.pictures_sent
    assert shown.about_before == "Picked by YouTube out of the video"
    assert shown.about_after == f"1920 \u00d7 1080, from {file}"
    assert office.events == ["asked", "answered", "writing", "written"]
    assert office.site.writes == [], "the words are not touched"
    kept = office.editor.changes(1)[0]
    assert kept.id == change_id
    assert office.editor.archive.picture(kept) == before


@pytest.mark.parametrize("answer", [a for a in Answer if a is not Answer.YES])
def test_without_a_yes_no_picture_is_sent(office: Office, file: Path, answer: Answer) -> None:
    office.desk.answer = answer
    with pytest.raises(Refused):
        set_it(office, file)
    assert office.site.pictures_sent == []


def test_a_no_to_a_picture_is_not_asked_again(office: Office, file: Path) -> None:
    for reason in ("please", "really"):
        with pytest.raises(Refused):
            set_it(office, file, reason=reason)
    assert len(office.desk.asked) == 1


def test_the_old_picture_comes_back(office: Office, file: Path) -> None:
    office.desk.answer = Answer.YES
    set_it(office, file)
    office.editor.undo(None, "back", nobody_leaves)
    assert len(office.desk.asked) == 2
    assert office.desk.asked[1].pictures[0].about_before == "Set by you"
    red, _, blue = Image.open(BytesIO(office.site.picture)).convert("RGB").getpixel((640, 360))  # type: ignore[misc]
    assert blue > 100 > red, "the navy one from before"


def test_an_undo_without_its_picture_is_said(office: Office, file: Path) -> None:
    office.desk.answer = Answer.YES
    change_id = set_it(office, file)
    (office.editor.archive.folder / f"{change_id}.jpg").unlink()
    with pytest.raises(Refused, match="not in the archive"):
        office.editor.undo(change_id, "back", nobody_leaves)


def test_pictures_and_words_share_the_limit_of_a_day(office: Office, file: Path) -> None:
    office.desk.answer = Answer.YES
    set_it(office, file)
    for i in range(2):
        office.editor.edit_video(FILM, "why", nobody_leaves, title=f"Take {i}")
    Image.new("RGB", (1280, 720), "green").save(file)
    with pytest.raises(Refused, match="3 a day"):
        set_it(office, file)


def test_somebody_else_was_faster(office: Office, file: Path) -> None:
    office.desk.answer = Answer.YES

    def by_somebody() -> None:
        office.site.picture = jpeg("white")
        office.site.videos[FILM].setdefault("contentDetails", {})["hasCustomThumbnail"] = True

    office.desk.meanwhile = by_somebody
    with pytest.raises(Refused, match="while the question was open"):
        set_it(office, file)
    assert office.site.pictures_sent == []


def test_a_lost_answer_and_a_refusal(office: Office, file: Path) -> None:
    office.desk.answer = Answer.YES
    office.site.lose_the_answer = True
    set_it(office, file)
    assert office.events[-2:] == ["writing", "written"], "there is another picture now, so it had arrived"
    office.site.lose_the_answer = False
    Image.new("RGB", (1280, 720), "green").save(file)
    office.site.fail_with = Reply(503, {})
    with pytest.raises(Refused, match="not clear"):
        set_it(office, file)
    assert office.events[-1] == "perhaps written"
    assert office.ledger.made_today() == 2
    Image.new("RGB", (1280, 720), "white").save(file)
    office.site.fail_with = Reply(403, {"error": {"message": "Verify your phone number first"}})
    with pytest.raises(YouTubeError, match="phone number"):
        set_it(office, file)
    assert office.ledger.made_today() == 2


def test_a_video_that_is_not_ready_and_one_that_is_not_ours(office: Office, file: Path) -> None:
    office.site.videos[SECRET]["status"]["uploadStatus"] = "uploaded"
    with pytest.raises(Refused, match="still working"):
        set_it(office, file, SECRET)
    with pytest.raises(YouTubeError, match="no such video"):
        set_it(office, file, FOREIGN)
    assert office.desk.asked == []


def test_nothing_but_the_picture_goes_along(tmp_path: Path) -> None:
    """Where it was taken, who took it, a comment, and a whole other file behind the last pixel."""
    path = tmp_path / "photo.jpg"
    image = Image.new("RGB", (1280, 720), "orange")
    exif = Image.Exif()
    exif[0x013B] = "Somebody With A Name"
    exif.get_ifd(0x8825)[1] = "N"
    image.save(path, exif=exif, comment=b"a secret comment")
    path.write_bytes(path.read_bytes() + b"PK a whole archive")
    sent = drawn_anew(unfolded(read(str(path))), short=False).data
    for secret in (b"Somebody", b"secret", b"PK a whole", b"Exif"):
        assert secret in path.read_bytes()
        assert secret not in sent


def test_a_photo_taken_sideways_stands_upright(tmp_path: Path) -> None:
    path = tmp_path / "photo.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6
    Image.new("RGB", (1280, 720), "orange").save(path, exif=exif)
    shot = drawn_anew(unfolded(read(str(path))), short=True)
    assert (shot.width, shot.height, shot.remark) == (720, 1280, "")


@pytest.mark.parametrize(
    ("size", "short", "becomes", "remark"),
    [
        ((1280, 720), False, (1280, 720), ""),
        ((7680, 4320), False, (3840, 2160), ""),
        ((1000, 1000), False, (1000, 1000), "black bars"),
        ((1080, 1920), False, (1080, 1920), "black bars"),
        ((1080, 1920), True, (1080, 1920), ""),
        ((4320, 7680), True, (2160, 3840), ""),
        ((1280, 720), True, (405, 720), "only the middle"),
        ((1000, 4000), True, (1000, 1778), "only the middle"),
    ],
)
def test_sizes(size: tuple[int, int], short: bool, becomes: tuple[int, int], remark: str) -> None:
    shot = drawn_anew(unfolded(jpeg("orange", size)), short=short)
    assert abs(shot.width - becomes[0]) <= 1
    assert shot.height == becomes[1]
    assert remark in shot.remark
    assert bool(remark) == bool(shot.remark)


def test_of_a_shorts_picture_the_middle_is_shown_and_sent(office: Office, tmp_path: Path) -> None:
    """Found on the real channel: YouTube cut half of the picture away, and nobody had been told."""
    wide = Image.new("RGB", (1280, 720), "orange")
    wide.paste("green", (440, 0, 840, 720))
    wide.save(tmp_path / "wide.png")
    office.site.videos[FILM] |= {
        "player": {"embedWidth": "405", "embedHeight": "720"},
        "contentDetails": {"duration": "PT37S"},
    }
    office.desk.answer = Answer.YES
    set_it(office, tmp_path / "wide.png")
    (shown,) = office.desk.asked[0].pictures
    assert "only the middle" in shown.remark
    assert base64.b64decode(shown.after) == office.site.pictures_sent[0]
    sent = Image.open(BytesIO(office.site.pictures_sent[0])).convert("RGB")
    assert sent.size == (405, 720)
    for x in (5, 400):
        red, green, _ = sent.getpixel((x, 300))  # type: ignore[misc]
        assert green > red


@pytest.mark.parametrize(
    ("wide", "high", "long", "short"),
    [
        ("405", "720", "PT37S", True),
        ("720", "720", "PT3M", True),
        ("405", "720", "PT3M1S", False),
        ("405", "720", "PT1H", False),
        ("1280", "720", "PT37S", False),
        (None, None, "PT37S", False),
        ("405", "720", "", False),
    ],
)
def test_what_a_short_is(office: Office, wide: str | None, high: str | None, long: str, short: bool) -> None:
    player = {"embedWidth": wide, "embedHeight": high} if wide else {}
    office.site.videos[FILM] |= {"player": player, "contentDetails": {"duration": long}}
    assert office.editor.youtube.video(FILM).short is short


def test_no_two_requests_for_a_picture_have_the_same_address(office: Office) -> None:
    """The clock of some computers stands still for several of them."""
    video = office.editor.youtube.video(FILM)
    for _ in range(50):
        office.editor.youtube.picture(video)
    asked = [url for url in office.site.looked if "maxres" in url]
    assert len(set(asked)) == len(asked) == 50


def test_the_old_picture_does_not_come_out_of_a_cache(office: Office, file: Path) -> None:
    """Found on the real channel: for two hours after a change YouTube's plain address still gave the one before."""
    office.desk.answer = Answer.YES
    set_it(office, file)
    office.editor.undo(None, "back", nobody_leaves)
    assert base64.b64decode(office.desk.asked[1].pictures[0].before) == office.site.pictures_sent[0]


@pytest.mark.parametrize("raw", [b"", b"client_secret", b"%PDF-1.7", b"GIF89a" + b"\0" * 90, jpeg("red")[:200]])
def test_what_is_no_picture_never_leaves(raw: bytes) -> None:
    with pytest.raises(PictureError, match="not a PNG, JPEG or WebP"):
        unfolded(raw)


def test_pictures_that_are_too_small_or_unfold_into_too_much(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(PictureError, match="only 320"):
        unfolded(jpeg("red", (320, 180)))
    monkeypatch.setattr(picture, "PIXELS_MOST", 1000)
    with pytest.raises(PictureError, match="more than 1,000 pixels"):
        unfolded(jpeg("red"))


@pytest.mark.parametrize(
    "path",
    [
        "",
        "new.png",
        "../new.png",
        "//evil.example/share/new.png",
        r"\\evil.example\share\new.png",
        r"/\evil.example\share\new.png",
        r"\\?\UNC\evil.example\share\new.png",
        r"\\.\pipe\new",
    ],
)
def test_another_computer_is_not_even_asked(monkeypatch: pytest.MonkeyPatch, path: str) -> None:
    if os.name != "nt" and path.startswith("/\\"):
        pytest.skip("a plain file name on this system")
    monkeypatch.setattr(Path, "is_file", lambda _: pytest.fail("touched"))
    with pytest.raises(FileError, match="whole path"):
        read(path)


def test_a_picture_in_hundreds_of_layers_is_not_even_opened(office: Office, tmp_path: Path) -> None:
    raw = jpeg("red")
    scan = raw[raw.index(b"\xff\xda") : -2]
    (tmp_path / "x.jpg").write_bytes(raw[:-2] + scan * 400 + raw[-2:])
    with pytest.raises(PictureError, match="too many layers"):
        set_it(office, tmp_path / "x.jpg")


def test_a_slow_picture_does_not_hold_up_the_others(
    office: Office, file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """While it is unfolded, another session has its turn."""

    def slow(raw: bytes, least: int = 1) -> Image.Image:
        with office.editor._alone(nobody_leaves):
            return unfolded(raw, least)

    monkeypatch.setattr("night_editor.editor.unfolded", slow)
    with pytest.raises(Refused, match="said no"):
        set_it(office, file)


PROGRAMS = ("night_editor.server", "night_editor.window", "night_editor.projector", "night_editor.picture")
TRY = """
import sys
sys.path.insert(0, {src!r})
import {program}
import PIL.Image
for name in {names!r}:
    try:
        __import__(name)
    except ImportError:
        continue
    raise SystemExit(name + " can be loaded")
"""


@pytest.mark.parametrize("program", PROGRAMS)
def test_what_is_walled_off_cannot_be_loaded(program: str) -> None:
    """In a program of its own, as it is started: in here another test may have loaded it before."""
    src = str(Path(night_editor.__file__).parent.parent)
    code = TRY.format(src=src, program=program, names=night_editor.WALLED_OFF)
    done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("name", ["x.tif", "x.png"])
def test_a_kind_of_picture_nobody_needs_is_none_here(office: Office, tmp_path: Path, name: str) -> None:
    Image.new("RGB", (1280, 720), "orange").save(tmp_path / name, "TIFF")
    with pytest.raises(PictureError, match="not a PNG, JPEG or WebP"):
        set_it(office, tmp_path / name)


def test_files_that_are_not_there_or_too_large(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(FileError, match=r"no file x\.png"):
        read(str(tmp_path / "x.png"))
    with pytest.raises(FileError, match="no file"):
        read(str(tmp_path))
    monkeypatch.setattr(picture, "FILE_MOST", 10)
    (tmp_path / "x.png").write_bytes(b"x" * 11)
    with pytest.raises(PictureError, match="larger"):
        read(str(tmp_path / "x.png"))


def test_a_proof_with_a_picture_survives_the_way_to_the_window(office: Office, file: Path) -> None:
    import json  # noqa: PLC0415

    with pytest.raises(Refused):
        set_it(office, file)
    proof = office.desk.asked[0]
    again = Proof.from_mapping(json.loads(proof.to_json()))
    assert again == proof
    assert again.fingerprint == proof.fingerprint


@pytest.mark.parametrize(
    "url",
    [
        "http://i.ytimg.com/x.jpg",
        "https://i.ytimg.com.evil.example/x.jpg",
        "https://evil.example/i.ytimg.com/x.jpg",
        "https://i.ytimg.com@evil.example/x.jpg",
        "https://i.ytimg.com:99/x.jpg",
        "file:///etc/passwd",
    ],
)
def test_pictures_are_fetched_from_one_place_only(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    monkeypatch.setattr("requests.Session.get", lambda *_, **__: pytest.fail("asked"))
    assert access.look(url) is None


def test_a_picture_that_comes_in_pieces(monkeypatch: pytest.MonkeyPatch) -> None:
    class Line:
        status_code = 200

        def __enter__(self) -> Line:
            return self

        def __exit__(self, *_: object) -> None: ...

        def iter_content(self, _: int) -> list[bytes]:
            return [b"one ", b"two ", b"three"]

    asked = {}
    monkeypatch.setattr("requests.Session.get", lambda _, url, **more: asked.update(more) or Line())
    assert access.look("https://i9.ytimg.com/vi/x/maxresdefault.jpg?sqp=a&rs=b") == b"one two three"
    assert asked["allow_redirects"] is False
    monkeypatch.setattr(access, "_PICTURE_MOST", 5)
    assert access.look("https://i.ytimg.com/x.jpg") is None

    def gone(*_: object, **__: object) -> None:
        raise NoNet

    monkeypatch.setattr("requests.Session.get", gone)
    assert access.look("https://i.ytimg.com/x.jpg") is None


def test_a_file_is_sent_as_it_is(monkeypatch: pytest.MonkeyPatch) -> None:
    sent = {}
    line = SimpleNamespace(
        request=lambda *a, **k: sent.update(k) or SimpleNamespace(status_code=200, json=dict), trust_env=False
    )
    session = access.Session(access.Permission.WRITE)
    monkeypatch.setattr(session, "_open", lambda: line)
    session.send("POST", "u", {}, b"\xff\xd8", {"Content-Type": "image/jpeg"})
    assert (sent["data"], sent["json"]) == (b"\xff\xd8", None)
    session.send("PUT", "u", {}, {"id": "x"}, {})
    assert (sent["data"], sent["json"]) == (None, {"id": "x"})


def test_a_picture_without_an_answer_from_the_place_it_is_at(office: Office, file: Path) -> None:
    office.site.picture = b""
    with pytest.raises(YouTubeError, match="could not be read") as said:
        set_it(office, file)
    assert not isinstance(said.value, NoAnswer)
    assert office.desk.asked == []


# --- Found on the real channel (2026-12-24): a yes that came to nothing ---------------------------------------------


def test_youtube_may_pick_another_picture_while_the_window_is_open(office: Office, file: Path) -> None:
    """A minute after an upload it still does, and nobody has changed anything."""
    office.desk.answer = Answer.YES
    office.desk.meanwhile = lambda: setattr(office.site, "picture", jpeg("green"))
    assert set_it(office, file)
    assert len(office.site.pictures_sent) == 1
