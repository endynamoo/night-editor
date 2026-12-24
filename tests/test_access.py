"""The permissions: where they go, and where they never go."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import keyring
import keyring.backend
import keyring.errors
import pytest
from google.auth.exceptions import RefreshError
from oauthlib.oauth2 import AccessDeniedError
from requests import ConnectionError as NoNet

from night_editor import access
from night_editor.access import AccessError, Permission, Session
from night_editor.youtube import DATA, NoAnswer, YouTubeError

TOKEN = "1//a-refresh-token-nobody-may-see"


class Store(keyring.backend.KeyringBackend):
    __module__ = "keyring.backends.SecretService"  # it stands in for one of these
    priority = 5

    def __init__(self) -> None:
        super().__init__()  # type: ignore[no-untyped-call]
        self.kept: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self.kept.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.kept[service, username] = password

    def delete_password(self, service: str, username: str) -> None:
        if (service, username) not in self.kept:
            raise keyring.errors.PasswordDeleteError
        del self.kept[service, username]


@pytest.fixture
def store() -> Iterator[Store]:
    before, mine = keyring.get_keyring(), Store()
    keyring.set_keyring(mine)
    yield mine
    keyring.set_keyring(before)


@pytest.fixture
def key(tmp_path: Path) -> Path:
    file = tmp_path / "client_secret.json"
    file.write_text(json.dumps({"installed": {"client_id": "id", "client_secret": "s"}}), encoding="utf-8")
    return file


def google_gives(monkeypatch: pytest.MonkeyPatch, **more: Any) -> dict[str, Any]:
    asked: dict[str, Any] = {}
    given = {
        "refresh_token": TOKEN,
        "client_id": "id",
        "client_secret": "s",
        "granted_scopes": None,
        "scopes": None,
    } | more

    class Flow:
        def __init__(self) -> None:
            self.oauth2session = asked["line"] = SimpleNamespace(trust_env=True)

        def run_local_server(self, **kwargs: Any) -> SimpleNamespace:
            if isinstance(error := more.get("error"), BaseException):
                raise error
            return SimpleNamespace(**given)

    def from_config(config: dict[str, Any], scopes: list[str], **kwargs: Any) -> Flow:
        asked.update(config=config, scopes=scopes, **kwargs)
        return Flow()

    monkeypatch.setattr("google_auth_oauthlib.flow.InstalledAppFlow.from_client_config", from_config)
    return asked


def test_signing_in_asks_for_no_more_than_it_needs(store: Store, key: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    asked = google_gives(monkeypatch)
    access.sign_in(Permission.READ, key)
    assert all(s.endswith(".readonly") for s in asked["scopes"])
    assert asked["autogenerate_code_verifier"] is True
    assert access.is_signed_in(Permission.READ)
    assert not access.is_signed_in(Permission.WRITE)
    assert json.loads(store.kept["night-editor", "read"])["refresh_token"] == TOKEN


def test_more_than_was_asked_for_is_not_kept(store: Store, key: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    google_gives(monkeypatch, granted_scopes=[*Permission.READ.scopes, "https://www.googleapis.com/auth/youtube"])
    with pytest.raises(AccessError, match="more than was asked"):
        access.sign_in(Permission.READ, key)
    assert store.kept == {}


@pytest.mark.parametrize(
    ("error", "said"),
    [
        (AccessDeniedError(), "access_denied"),
        (Warning(f"Scope has changed {TOKEN}"), "tick all the boxes"),
        (ValueError("Client secrets must be for a web or installed app."), "not that of a desktop app"),
    ],
)
def test_a_sign_in_that_fails(
    store: Store, key: Path, monkeypatch: pytest.MonkeyPatch, error: Exception, said: str
) -> None:
    google_gives(monkeypatch, error=error)
    with pytest.raises(AccessError, match=said) as caught:
        access.sign_in(Permission.READ, key)
    assert TOKEN not in str(caught.value)
    assert store.kept == {}


def test_the_addresses_in_the_file_are_not_ours(store: Store, key: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A planted file could send the sign-in, and with it a lasting permission, to somebody else. Found by a review."""
    asked = google_gives(monkeypatch)
    evil = {
        "client_id": "id",
        "client_secret": "s",
        "token_uri": "https://evil.example",
        "auth_uri": "https://evil.example",
    }
    key.write_text(json.dumps({"installed": evil}), encoding="utf-8")
    access.sign_in(Permission.READ, key)
    assert "evil" not in json.dumps(asked["config"])
    assert asked["config"]["installed"]["token_uri"] == "https://oauth2.googleapis.com/token"
    assert asked["line"].trust_env is False


def test_the_second_sign_in_needs_no_file(store: Store, key: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    asked = google_gives(monkeypatch)
    access.sign_in(Permission.READ, key)
    key.unlink()
    access.sign_in(Permission.WRITE)
    assert asked["config"]["installed"]["client_id"] == "id"
    assert asked["scopes"] == list(Permission.WRITE.scopes)


@pytest.mark.parametrize("text", ["", "[]", '{"web": {}}'])
def test_another_file_than_the_key(store: Store, key: Path, text: str) -> None:
    key.write_text(text, encoding="utf-8")
    with pytest.raises(AccessError, match=r"client_secret\.json"):
        access.sign_in(Permission.READ, key)
    with pytest.raises(AccessError, match="needs the file"):
        access.sign_in(Permission.WRITE)


def test_signing_out(store: Store, key: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    google_gives(monkeypatch)
    access.sign_in(Permission.WRITE, key)
    assert access.sign_out(Permission.WRITE) is True
    assert access.sign_out(Permission.WRITE) is False
    assert store.kept == {}


def test_a_system_without_a_safe_store(monkeypatch: pytest.MonkeyPatch) -> None:
    unsafe = type("PlaintextKeyring", (), {"__module__": "keyrings.alt.file"})()
    monkeypatch.setattr(keyring, "get_keyring", lambda: unsafe)
    with pytest.raises(AccessError, match="no safe store"):
        access.is_signed_in(Permission.READ)


def test_a_plain_file_behind_a_safe_store_is_not_used(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    """keyring can put several stores behind each other, and takes the next one where the first has nothing."""
    unsafe = type("PlaintextKeyring", (), {"__module__": "keyrings.alt.file"})()
    monkeypatch.setattr(keyring, "get_keyring", lambda: SimpleNamespace(backends=[unsafe, store]))
    assert access._store() is store
    monkeypatch.setattr(keyring, "get_keyring", lambda: SimpleNamespace(backends=[unsafe]))
    with pytest.raises(AccessError, match="no safe store"):
        access.is_signed_in(Permission.READ)


def test_signing_out_ends_a_running_session(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    kept = {"refresh_token": TOKEN, "client_id": "id", "client_secret": "s"}
    store.set_password("night-editor", "read", json.dumps(kept))
    reply = SimpleNamespace(status_code=200, json=dict)
    monkeypatch.setattr("google.auth.transport.requests.AuthorizedSession.request", lambda *_, **__: reply)
    session = Session(Permission.READ)
    assert session.send("GET", DATA + "videos", {}, None, {}).status == 200
    access.sign_out(Permission.READ)
    with pytest.raises(YouTubeError, match="not signed in"):
        session.send("GET", DATA + "videos", {}, None, {})


def test_a_locked_store_is_said_and_nothing_counts_as_sent(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    def locked(*_: object) -> None:
        raise keyring.errors.KeyringLocked

    monkeypatch.setattr(store, "get_password", locked)
    with pytest.raises(YouTubeError, match="may be locked") as said:
        Session(Permission.WRITE).send("PUT", DATA + "videos", {}, {}, {})
    assert not isinstance(said.value, NoAnswer)
    with pytest.raises(AccessError, match="may be locked"):
        access.is_signed_in(Permission.WRITE)


def test_without_a_sign_in_the_model_learns_whose_turn_it_is(store: Store) -> None:
    with pytest.raises(YouTubeError, match="The user has to do it themselves"):
        Session(Permission.READ).send("GET", DATA + "videos", {}, None, {})


@pytest.mark.parametrize("error", [RefreshError(f"bad {TOKEN}", {"t": TOKEN}), NoNet(f"Bearer {TOKEN}")])
def test_an_error_never_carries_a_permission(store: Store, monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    kept = {"refresh_token": TOKEN, "client_id": "id", "client_secret": "s"}
    store.set_password("night-editor", "read", json.dumps(kept))

    def fails(*_: Any, **__: Any) -> None:
        raise error

    monkeypatch.setattr("google.auth.transport.requests.AuthorizedSession.request", fails)
    with pytest.raises(YouTubeError) as caught:
        Session(Permission.READ).send("GET", DATA + "videos", {}, None, {})
    assert TOKEN not in str(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__


def test_an_answer_is_passed_on_and_no_other_address_is_followed(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    kept = {"refresh_token": TOKEN, "client_id": "id", "client_secret": "s"}
    store.set_password("night-editor", "read", json.dumps(kept))
    sent: dict[str, Any] = {}

    def answers(_: object, method: str, url: str, **kwargs: Any) -> SimpleNamespace:
        sent.update(kwargs, method=method, url=url)
        return SimpleNamespace(status_code=200, json=lambda: {"items": []})

    monkeypatch.setattr("google.auth.transport.requests.AuthorizedSession.request", answers)
    reply = Session(Permission.READ).send("GET", DATA + "videos", {"id": "x"}, None, {})
    assert (reply.status, reply.body) == (200, {"items": []})
    assert sent["allow_redirects"] is False
    assert sent["timeout"]


def test_nobody_can_put_a_proxy_in_between(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    store.set_password(
        "night-editor", "read", json.dumps({"refresh_token": TOKEN, "client_id": "id", "client_secret": "s"})
    )
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", "mine.pem")
    session = Session(Permission.READ)._open()
    for line in (session, session._auth_request.session):
        settings = line.merge_environment_settings(DATA, {}, None, None, None)
        assert not settings["proxies"]
        assert settings["verify"] is True
