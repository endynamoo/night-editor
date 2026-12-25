"""A new video: private in any case, and only the very file that was looked at."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any, get_args

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from requests import ConnectionError as NoNet

from night_editor import access, film
from night_editor.desk import Answer
from night_editor.editor import Refused
from night_editor.files import FileError
from night_editor.film import Film, look_at
from night_editor.proof import Moving, Proof
from night_editor.server import Category
from night_editor.youtube import CATEGORIES, UPLOAD, NoAnswer, Reply, VideoText, YouTubeError
from tests.conftest import Office
from tests.fakes import NEW, box, mp4, nobody_leaves, track

TEXT = VideoText("A new film", "With a line.\n\nhttps://example.com", ("vr", "sword"))  # not in YouTube's order


@pytest.fixture
def file(tmp_path: Path) -> Path:
    path = tmp_path / "film.mp4"
    path.write_bytes(mp4((1080, 1920)))
    return path


def test_a_yes_uploads_what_was_shown_and_it_is_private(office: Office, file: Path) -> None:
    office.desk.answer = Answer.YES
    done = office.editor.upload(str(file), TEXT, "why", nobody_leaves)

    proof = office.desk.asked[0]
    digest = hashlib.sha256(file.read_bytes()).hexdigest()
    assert proof.moving == Moving(str(file), digest, 1080, 1920, 37)
    assert proof.video
    assert proof.video.about == "1080 \u00d7 1920, 0:37 long, 0.0 MB"
    assert proof.video.settings == "Gaming \u00b7 spoken language de, words in en \u00b7 not made for kids"
    assert "private" in proof.target
    ((data, body),) = office.site.uploads
    assert data == file.read_bytes()
    assert body["status"] == {"privacyStatus": "private", "selfDeclaredMadeForKids": False}
    shown = {c.field: c.after for c in proof.changes}
    sent = body["snippet"]
    assert shown == {"Title": sent["title"], "Description": sent["description"], "Tags": "\n".join(sent["tags"])}
    assert (done.video.id, done.video.privacy, done.state) == (NEW, "private", "as approved")
    assert office.events == ["asked", "answered", "writing", "written"]
    assert office.editor.changes(1)[0].video_id == NEW


@pytest.mark.parametrize("answer", [a for a in Answer if a is not Answer.YES])
def test_without_a_yes_nothing_is_uploaded(office: Office, file: Path, answer: Answer) -> None:
    office.desk.answer = answer
    for _ in range(2):
        with pytest.raises(Refused):
            office.editor.upload(str(file), TEXT, "why", nobody_leaves)
    assert office.site.uploads == []
    assert len(office.desk.asked) == (1 if answer is Answer.NO else 2), "a No is not asked again"


def test_made_for_kids_is_shown(office: Office, file: Path) -> None:
    office.desk.answer = Answer.YES
    office.editor.upload(str(file), TEXT, "why", nobody_leaves, for_kids=True)
    proof = office.desk.asked[0]
    assert proof.video and proof.video.settings.endswith("\u00b7 made for kids")
    assert office.site.uploads[0][1]["status"]["selfDeclaredMadeForKids"] is True


def test_a_category_can_be_named_and_is_shown(office: Office, file: Path) -> None:
    office.desk.answer = Answer.YES
    office.editor.upload(str(file), TEXT, "why", nobody_leaves, category="Science & Technology")
    proof = office.desk.asked[0]
    assert proof.video and proof.video.settings.startswith("Science & Technology")
    assert office.site.uploads[0][1]["snippet"]["categoryId"] == "28"


def test_all_categories_a_model_can_name_are_known() -> None:
    assert set(get_args(Category)) == set(CATEGORIES.values())


def test_a_video_that_is_not_private_after_all_is_said(office: Office, file: Path) -> None:
    office.desk.answer = Answer.YES
    office.site.garble = lambda status: status.update(privacyStatus="public")
    with pytest.raises(Refused, match=f"{NEW} does not read as approved"):
        office.editor.upload(str(file), TEXT, "why", nobody_leaves)
    assert office.events[-1] == "not as approved"


def test_an_upload_counts_and_cannot_be_undone_here(office: Office, file: Path) -> None:
    office.desk.answer = Answer.YES
    office.editor.upload(str(file), TEXT, "why", nobody_leaves)
    assert office.ledger.made_today() == 1
    with pytest.raises(Refused, match="cannot delete"):
        office.editor.undo(None, "back", nobody_leaves)


def test_a_lost_answer_and_a_refusal(office: Office, file: Path) -> None:
    office.desk.answer = Answer.YES
    office.site.lose_the_answer = True
    with pytest.raises(Refused, match="newest `videos`"):
        office.editor.upload(str(file), TEXT, "why", nobody_leaves)
    assert office.events[-1] == "perhaps written"
    office.site.fail_with = Reply(400, {"error": {"message": "uploadLimitExceeded"}})
    with pytest.raises(YouTubeError, match="uploadLimitExceeded"):
        office.editor.upload(str(file), VideoText("Another", "", ()), "why", nobody_leaves)
    assert office.events[-1] == "not written"
    assert office.ledger.made_today() == 1


def test_words_youtube_would_not_take(office: Office, file: Path) -> None:
    with pytest.raises(Refused, match="title is empty"):
        office.editor.upload(str(file), VideoText(" ", "", ()), "why", nobody_leaves)
    assert office.desk.asked == []


def test_a_proof_of_a_video_survives_the_way_to_the_window(office: Office, file: Path) -> None:
    with pytest.raises(Refused):
        office.editor.upload(str(file), TEXT, "why", nobody_leaves)
    proof = office.desk.asked[0]
    assert Proof.from_mapping(json.loads(proof.to_json())) == proof


def test_what_was_uploaded_here_moves_again_when_it_is_published(office: Office, file: Path) -> None:
    office.desk.answer = Answer.YES
    office.editor.upload(str(file), TEXT, "why", nobody_leaves)
    office.desk.answer = Answer.NOBODY
    file.with_name("other.mp4").write_bytes(mp4(seconds=5))
    for change, moves in (
        (lambda: None, True),
        (lambda: file.write_bytes(mp4(seconds=5)), False),
        (file.unlink, False),
    ):
        change()
        with pytest.raises(Refused):
            office.editor.set_visibility(NEW, "public", "", "why", nobody_leaves)
        proof = office.desk.asked[-1]
        assert bool(proof.moving) is moves, "only the very file that was uploaded"
        assert proof.words == TEXT.description


# --- The file -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "about"),
    [
        (mp4(), "1920 \u00d7 1080, 0:37 long"),
        (mp4((1920, 1080), turned=True), "1080 \u00d7 1920, 0:37 long"),
        (mp4(seconds=3725), "1920 \u00d7 1080, 1:02:05 long"),
    ],
)
def test_what_a_file_says_of_itself(tmp_path: Path, raw: bytes, about: str) -> None:
    (tmp_path / "x.MOV").write_bytes(raw)
    seen = look_at(str(tmp_path / "x.MOV"))
    assert seen.about.startswith(about)
    assert (seen.size, seen.sha256) == (len(raw), hashlib.sha256(raw).hexdigest())
    assert not seen.says_where


def test_where_it_was_filmed_is_noticed(office: Office, tmp_path: Path) -> None:
    (tmp_path / "x.mp4").write_bytes(mp4(more=box(b"\xa9xyz", b"+52.5+013.4/")))
    with pytest.raises(Refused):
        office.editor.upload(str(tmp_path / "x.mp4"), TEXT, "why", nobody_leaves)
    assert "where it was filmed" in office.desk.asked[0].notes[0]


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"client_secret",
        b"PK\x03\x04" + bytes(99),
        mp4()[:-5],
        mp4()[:200],
        mp4((0, 0)),
        mp4((9000, 100)),
        box(b"free", b"G" * 188 * 9) + mp4(),
        box(b"ftyp", b"G" * 1880) + mp4()[16:],
        box(b"ftyp") + box(b"mdat"),
        box(b"ftyp") + bytes(4) + b"free",
        box(b"ftyp") + box(b"moov") + box(b"mdat"),
    ],
)
def test_what_is_no_video_never_leaves(tmp_path: Path, raw: bytes) -> None:
    (tmp_path / "x.mp4").write_bytes(raw)
    with pytest.raises(FileError, match=r"not a whole MP4 or MOV|there are 0"):
        look_at(str(tmp_path / "x.mp4"))


@pytest.mark.parametrize(
    "raw",
    [mp4(tracks=track((320, 180), 5) + track((640, 360), 9)), mp4(kind=b"soun"), mp4() + box(b"moof")],
)
def test_there_is_one_film_in_one_piece(tmp_path: Path, raw: bytes) -> None:
    (tmp_path / "x.mp4").write_bytes(raw)
    with pytest.raises(FileError, match=r"one film|fragmented"):
        look_at(str(tmp_path / "x.mp4"))


def test_a_file_cannot_make_itself_shorter_or_larger_than_its_film(tmp_path: Path) -> None:
    (tmp_path / "x.mp4").write_bytes(mp4(tracks=track((320, 180), 20, says=(3840, 2160)), says_seconds=3))
    seen = look_at(str(tmp_path / "x.mp4"))
    assert (seen.width, seen.height, seen.seconds) == (320, 180, 20)


def test_a_space_more_is_the_same_upload(office: Office, file: Path) -> None:
    for i in range(1, 4):
        text = VideoText(f"A{' ' * i}film", f"One.{' ' * i}\nTwo.", ("vr",))
        with pytest.raises(Refused):
            office.editor.upload(str(file), text, "why", nobody_leaves)
    assert len(office.desk.asked) == 1


def test_who_leaves_during_an_upload_has_not_made_a_change(office: Office, file: Path) -> None:
    class Gone(BaseException): ...

    def left() -> None:
        if "writing" in office.events:
            raise Gone

    office.desk.answer = Answer.YES
    with pytest.raises(Gone):
        office.editor.upload(str(file), TEXT, "why", left)
    assert office.events[-1] == "not written"
    assert office.ledger.made_today() == 0


def test_only_endings_that_play(tmp_path: Path) -> None:
    for name in ("x.exe", "x.mp4.lnk", "x"):
        (tmp_path / name).write_bytes(mp4())
        with pytest.raises(FileError, match="only MP4 and MOV"):
            look_at(str(tmp_path / name))
    with pytest.raises(FileError, match="whole path"):
        look_at("x.mp4")


def test_a_file_of_endless_boxes_ends(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(film, "_BOXES_MOST", 5)
    (tmp_path / "x.mp4").write_bytes(box(b"free") * 9 + mp4())
    with pytest.raises(FileError):
        look_at(str(tmp_path / "x.mp4"))


# --- The way to YouTube, with a line that breaks --------------------------------------------------------------------

PLACE = UPLOAD + "videos?uploadType=resumable&upload_id=abc"


class Answered:
    def __init__(self, status: int, headers: Mapping[str, str] | None = None, body: Any = None) -> None:
        self.status_code, self.headers, self._body = status, dict(headers or {}), body
        self.ok = status < 400

    def json(self) -> Any:
        if self._body is None:
            raise ValueError
        return self._body


class Line:
    """YouTube's side of an upload. `trouble` is asked before each piece and may answer or break something itself."""

    def __init__(self, place: str = PLACE) -> None:
        self.place, self.got, self.size = place, b"", 0
        self.asked: list[tuple[str, str]] = []
        self.trouble: Callable[[int, bytes], Answered | None] = lambda _, __: None
        self.pieces = 0
        self.first = 200
        self.now: int | None = None  # what it says from now on; 0: signed out
        self.slow = 0  # so often it has everything and is not done yet

    def request(self, method: str, url: str, **more: Any) -> Answered:
        assert more["allow_redirects"] is False
        headers = more["headers"]
        self.asked.append((method, headers.get("Content-Range", "")))
        if method == "POST":
            self.size = int(headers["X-Upload-Content-Length"])
            return Answered(self.first, {"Location": self.place})
        if self.now is not None:
            if not self.now:
                raise YouTubeError("not signed in")
            return Answered(self.now)
        assert url == self.place
        if not more["data"] and headers["Content-Range"].startswith("bytes */"):
            return self._state()
        self.pieces += 1
        if (said := self.trouble(self.pieces, more["data"])) is not None:
            return said
        start = int(headers["Content-Range"].split()[1].split("-")[0])
        assert start == len(self.got), "each byte once"
        self.got += more["data"]
        return self._state()

    def _state(self) -> Answered:
        if len(self.got) == self.size:
            if self.slow:
                self.slow -= 1
                return Answered(308, {"Range": f"bytes=0-{self.size - 1}"})
            return Answered(200, body={"id": NEW})
        return Answered(308, {"Range": f"bytes=0-{len(self.got) - 1}"} if self.got else {})


@pytest.fixture
def line(monkeypatch: pytest.MonkeyPatch) -> Line:
    made = Line()
    monkeypatch.setattr(access.Session, "_open", lambda _: made)
    monkeypatch.setattr(access, "_PIECE", 256)
    monkeypatch.setattr("time.sleep", lambda _: None)
    return made


def send(film: Film, check: Callable[[], None] = nobody_leaves) -> Reply:
    return access.Session(access.Permission.WRITE).upload(UPLOAD + "videos", {}, {}, film, check)


def test_the_whole_file_arrives_in_pieces(line: Line, file: Path) -> None:
    assert send(look_at(str(file))) == Reply(200, {"id": NEW})
    assert line.got == file.read_bytes()
    assert line.pieces > 3


@pytest.mark.parametrize("arrived", [0, 100, 256])
@pytest.mark.parametrize("when", [1, 3])
def test_a_line_that_breaks_goes_on_where_it_was(line: Line, file: Path, arrived: int, when: int) -> None:
    def breaks(n: int, data: bytes) -> None:
        if n == when:
            line.got += data[:arrived]
            raise NoNet

    line.trouble = breaks
    assert send(look_at(str(file))).status == 200
    assert line.got == file.read_bytes()


def test_trouble_at_youtube_is_waited_for(line: Line, file: Path) -> None:
    line.trouble = lambda n, _: Answered(503) if n in {2, 3} else None
    assert send(look_at(str(file))).status == 200
    assert line.got == file.read_bytes()


def test_a_line_that_stays_broken(line: Line, file: Path) -> None:
    def breaks(n: int, _: bytes) -> None:
        if n >= 2:
            raise NoNet

    line.trouble = breaks
    with pytest.raises(YouTubeError, match="never got all of it") as said:
        send(look_at(str(file)))
    assert not isinstance(said.value, NoAnswer), "without the last piece there is no video"


def test_a_line_that_breaks_at_the_very_end_leaves_it_open(line: Line, file: Path) -> None:
    seen = look_at(str(file))

    def breaks(_: int, data: bytes) -> Answered | None:
        return Answered(503) if len(line.got) + len(data) == seen.size else None

    line.trouble = breaks
    with pytest.raises(NoAnswer):
        send(seen)


# What a review broke (2026-12-24, 0.2.0): the video was there, and the log said "not written".
@pytest.mark.parametrize("status", [401, 403, 404, 410, 429, None])
def test_a_refusal_after_a_lost_end_is_no_sure_no(line: Line, file: Path, status: int | None) -> None:
    seen = look_at(str(file))

    def breaks(_: int, data: bytes) -> None:
        if len(line.got) + len(data) == seen.size:
            line.got += data
            line.now = status if status else 0
            raise NoNet

    line.trouble = breaks
    with pytest.raises(NoAnswer):
        send(seen)


@settings(max_examples=400, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    what=st.lists(st.sampled_from(["ok", "lost before", "lost after", "503", "503 after", "401", "part"]), max_size=14),
    arrived=st.integers(0, 256),
)
def test_however_the_line_breaks_a_sure_no_is_one(
    line: Line, file: Path, monkeypatch: pytest.MonkeyPatch, what: list[str], arrived: int
) -> None:
    """Whatever happens in whatever order: said to be there, it is there whole. Said not to be there, it is not."""
    events = iter(what)
    calm = Line()

    def request(method: str, url: str, **more: Any) -> Answered:
        event = next(events, "ok") if method == "PUT" else "ok"
        if event == "lost before":
            raise NoNet
        if event in {"503", "401"}:
            return Answered(int(event))
        if event == "part" and more["data"]:
            calm.got += more["data"][:arrived]
            return calm._state()
        said = calm.request(method, url, **more)
        if event == "lost after":
            raise NoNet
        return Answered(503) if event == "503 after" else said

    monkeypatch.setattr(access.Session, "_open", lambda _: SimpleNamespace(request=request))
    seen = look_at(str(file))
    try:
        said = send(seen)
    except NoAnswer:
        return
    except YouTubeError:
        assert len(calm.got) < seen.size
        return
    if said.status == 200:
        assert calm.got == file.read_bytes()
    else:
        assert len(calm.got) < seen.size


def test_an_end_that_arrived_is_only_asked_for_again(line: Line, file: Path) -> None:
    seen = look_at(str(file))
    line.slow = 2
    assert send(seen) == Reply(200, {"id": NEW})
    assert line.got == file.read_bytes()


def test_trouble_before_the_first_piece_is_a_sure_no(line: Line, file: Path) -> None:
    line.first = 503
    with pytest.raises(YouTubeError, match="nothing was sent") as said:
        send(look_at(str(file)))
    assert not isinstance(said.value, NoAnswer)


@pytest.mark.parametrize("change", ["other", "longer", "shorter"])
def test_a_file_changed_after_the_question_never_becomes_a_video(line: Line, file: Path, change: str) -> None:
    seen, raw = look_at(str(file)), file.read_bytes()
    file.write_bytes({"other": b"X" + raw[1:], "longer": raw + b"X", "shorter": raw[:-1]}[change])
    with pytest.raises(YouTubeError, match="not the one any more"):
        send(seen)
    assert len(line.got) < seen.size


def test_what_is_sent_again_is_what_was_read_the_first_time(line: Line, file: Path) -> None:
    """While the line is broken, somebody changes what was read already."""
    raw = file.read_bytes()

    def breaks(n: int, _: bytes) -> None:
        if n == 1:
            file.write_bytes(b"X" * 256 + raw[256:])
            raise NoNet

    line.trouble = breaks
    send(look_at(str(file)))
    assert line.got == raw


@pytest.mark.parametrize(
    "place",
    [
        "",
        "http://youtube.googleapis.com/upload/youtube/v3/videos?upload_id=a",
        "https://evil.example/upload/youtube/v3/videos?upload_id=a",
        "https://youtube.googleapis.com.evil.example/upload/youtube/v3/videos?upload_id=a",
        "https://evil.example?https://youtube.googleapis.com/upload/youtube/v3/videos?upload_id=a",
    ],
)
def test_the_file_goes_to_no_other_place(line: Line, file: Path, place: str) -> None:
    line.place = place
    with pytest.raises(YouTubeError, match="not one of its own"):
        send(look_at(str(file)))
    assert line.pieces == 0


def test_a_refusal_in_the_middle_is_passed_on(line: Line, file: Path) -> None:
    line.trouble = lambda n, _: Answered(403, body={"error": {"message": "no"}}) if n == 2 else None
    assert send(look_at(str(file))) == Reply(403, {"error": {"message": "no"}})


def test_who_leaves_during_an_upload_leaves_no_video(line: Line, file: Path) -> None:
    class Gone(BaseException): ...

    def left() -> None:
        if line.pieces == 2:
            raise Gone

    with pytest.raises(Gone):
        send(look_at(str(file)), left)
    assert len(line.got) < line.size


# --- Found on the real channel (2026-12-24): a false alarm ----------------------------------------------------------


def test_the_tags_of_a_new_video_may_come_half_a_minute_later(office: Office, file: Path) -> None:
    office.desk.answer, office.site.tags_late = Answer.YES, 8
    assert office.editor.upload(str(file), TEXT, "why", nobody_leaves).state == "as approved"
    assert 30 <= sum(office.waited) <= 80
    assert office.events[-1] == "written"


def test_tags_that_never_come_are_told(office: Office, file: Path) -> None:
    office.desk.answer, office.site.tags_late = Answer.YES, 999
    with pytest.raises(Refused, match="does not read as approved"):
        office.editor.upload(str(file), TEXT, "why", nobody_leaves)
    assert sum(office.waited) < 100
