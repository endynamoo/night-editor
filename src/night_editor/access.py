"""The user's permissions: asked for in the browser, kept in the system's own store, used and never shown.

Two of them, so that a computer that only reads holds nothing that could write.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable, Mapping
from enum import Enum
from pathlib import Path
from typing import Any, cast

import keyring
import keyring.errors
import requests
from google.auth.exceptions import GoogleAuthError, RefreshError
from google.auth.transport.requests import AuthorizedSession, Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow, WSGITimeoutError
from oauthlib.oauth2 import OAuth2Error
from requests import RequestException

from night_editor.errors import NightEditorError
from night_editor.film import Film
from night_editor.settings import APP
from night_editor.youtube import NoAnswer, Reply, YouTubeError

_TOKEN_AT = "https://oauth2.googleapis.com/token"  # noqa: S105  (an address)
_SECONDS = 30
_GOOGLE = {"auth_uri": "https://accounts.google.com/o/oauth2/auth", "token_uri": _TOKEN_AT}


class Permission(Enum):
    READ = "read"
    WRITE = "write"

    @property
    def scopes(self) -> tuple[str, ...]:
        base = "https://www.googleapis.com/auth/"
        if self is Permission.READ:
            return (base + "youtube.readonly", base + "yt-analytics.readonly")
        return (base + "youtube.force-ssl",)


class AccessError(NightEditorError):
    """No permission, or no safe place to keep one."""


def _kept(permission: Permission) -> str | None:
    try:
        return _store().get_password(APP, permission.value)
    except keyring.errors.KeyringError:
        raise AccessError("the system's store for secrets does not open; it may be locked") from None


# The stores of the systems themselves. keyring knows more, and among those that can be added are plain files.
_STORES = {f"keyring.backends.{name}" for name in ("Windows", "macOS", "SecretService", "libsecret", "kwallet")}


def _store() -> keyring.backend.KeyringBackend:
    """The system's store. A plain file, or none at all, is no place for this."""
    chosen = keyring.get_keyring()
    for store in getattr(chosen, "backends", [chosen]):  # keyring can put several behind each other
        if type(store).__module__ in _STORES:
            return cast("keyring.backend.KeyringBackend", store)
    raise AccessError("this system has no safe store for secrets (Credential Manager, Keychain or Secret Service)")


def _google_client(key: Mapping[str, Any]) -> dict[str, Any]:
    """Only the name and the secret are taken. The addresses are ours: others would send the sign-in somewhere else."""
    return {"installed": {"client_id": key["client_id"], "client_secret": key["client_secret"], **_GOOGLE}}


def _client(client_file: Path | None) -> dict[str, Any]:
    """The user's own key: out of the file from Google Cloud, or the one of the other permission."""
    if client_file is not None:
        try:
            data = json.loads(client_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise AccessError(f"{client_file.name} cannot be read") from None
        key = data.get("installed") if isinstance(data, dict) else None
        if not isinstance(key, dict) or not all(isinstance(key.get(k), str) for k in ("client_id", "client_secret")):
            raise AccessError(f"{client_file.name} is not the file of a desktop app from Google Cloud")
        return _google_client(key)
    for permission in Permission:
        if kept := _kept(permission):
            return _google_client(json.loads(kept))
    raise AccessError("the first sign-in needs the file from Google Cloud: night-editor setup")


def sign_in(permission: Permission, client_file: Path | None = None) -> None:
    """Opens the browser. What comes back goes straight into the store."""
    store, client = _store(), _client(client_file)
    try:
        flow = InstalledAppFlow.from_client_config(
            client, scopes=list(permission.scopes), autogenerate_code_verifier=True
        )
        flow.oauth2session.trust_env = False  # as in Session: no proxy out of the surroundings
        given = flow.run_local_server(
            port=0,
            open_browser=True,
            timeout_seconds=300,
            prompt="consent select_account",
            authorization_prompt_message="Your browser opens now. If it does not, open this:\n\n{url}\n",
            success_message="Night Editor: thank you, you can close this page.",
        )
    except WSGITimeoutError:
        raise AccessError("nobody finished the sign-in within five minutes") from None
    except OAuth2Error as error:
        raise AccessError(f"Google did not allow it ({error.error})") from None
    except Warning:  # oauthlib raises one when the boxes on Google's page were not all ticked, or more came back
        raise AccessError("what Google allowed is not what was asked for; please tick all the boxes there") from None
    except (KeyError, ValueError):
        raise AccessError("Google Cloud's file is not that of a desktop app") from None
    if not given.refresh_token:
        raise AccessError("Google gave no lasting permission; please try again")
    if set(given.granted_scopes or given.scopes or ()) - set(permission.scopes):
        raise AccessError("Google gave more than was asked for, so it was not kept")
    kept = {"refresh_token": given.refresh_token, "client_id": given.client_id, "client_secret": given.client_secret}
    store.set_password(APP, permission.value, json.dumps(kept))


def sign_out(permission: Permission) -> bool:
    try:
        _store().delete_password(APP, permission.value)
    except keyring.errors.PasswordDeleteError:
        return False
    return True


def is_signed_in(permission: Permission) -> bool:
    return _kept(permission) is not None


_PLACE = re.compile(r"https://[a-z-]{1,40}\.googleapis\.com/upload/youtube/v3/videos\?[^\s\\]+")
_PIECE = 8 * 1024 * 1024  # a multiple of 256 KB, says YouTube
_TRIES = 8
_MORE = 308  # "go on"
_TROUBLE = 500

_PICTURES = re.compile(r"https://i\d{0,2}\.ytimg\.com/[^\s\\]*")
_PICTURE_MOST = 20 * 1024 * 1024


def look(url: str) -> bytes | None:
    """A picture from the place where YouTube shows them, and from nowhere else. No permission goes along."""
    if not _PICTURES.fullmatch(url):
        return None
    line = requests.Session()
    line.trust_env = False
    data = b""
    try:
        with line.get(url, timeout=_SECONDS, allow_redirects=False, stream=True) as r:
            if r.status_code != requests.codes.ok:
                return None
            for part in r.iter_content(64 * 1024):
                data += part
                if len(data) > _PICTURE_MOST:
                    return None
    except RequestException:
        return None
    return data


class Session:
    """A `Transport` with one permission. Each request looks into the store, so that a `logout` is one at once."""

    def __init__(self, permission: Permission) -> None:
        self._permission = permission
        self._session: AuthorizedSession | None = None
        self._kept = ""

    def _open(self) -> AuthorizedSession:
        try:
            kept = _kept(self._permission)
        except AccessError as error:  # nothing was sent, and whoever wrote the request has to know that
            raise YouTubeError(str(error)) from None
        if kept is None:
            self._session = None
            more = " --write" if self._permission is Permission.WRITE else ""
            raise YouTubeError(
                f"not signed in. The user has to do it themselves, in a terminal: night-editor login{more}"
            )
        if self._session is None or kept != self._kept:
            data = json.loads(kept)
            # Not through a proxy, a certificate or a .netrc that somebody put into our surroundings. Whoever writes the
            # settings of an MCP server writes its environment too, and the permission goes over this line.
            line = requests.Session()
            line.trust_env = False
            self._session = AuthorizedSession(
                Credentials(
                    token=None,
                    refresh_token=data["refresh_token"],
                    client_id=data["client_id"],
                    client_secret=data["client_secret"],
                    token_uri=_TOKEN_AT,
                    scopes=list(self._permission.scopes),
                ),
                auth_request=Request(line),
            )
            self._session.trust_env = False
            self._kept = kept
        return self._session

    def send(
        self,
        method: str,
        url: str,
        params: Mapping[str, str],
        body: Mapping[str, Any] | bytes | None,
        headers: Mapping[str, str],
    ) -> Reply:
        # `from None`: an error of these libraries can carry the request, and that carries the token.
        try:
            r = self._open().request(
                method,
                url,
                params=dict(params),
                json=None if isinstance(body, bytes) else body,
                data=body if isinstance(body, bytes) else None,
                headers=dict(headers),
                timeout=_SECONDS,
                allow_redirects=False,
            )
        except RefreshError:
            self._session = None
            raise YouTubeError(
                "Google no longer accepts the sign-in. The user has to sign in again: night-editor login"
            ) from None
        except (GoogleAuthError, RequestException):
            raise NoAnswer("YouTube could not be reached") from None
        return _reply(r)

    def upload(
        self, url: str, params: Mapping[str, str], body: Mapping[str, Any], film: Film, check: Callable[[], None]
    ) -> Reply:
        size = {"X-Upload-Content-Length": str(film.size), "X-Upload-Content-Type": "video/*"}
        try:
            r = self._open().request(
                "POST", url, params=dict(params), json=body, headers=size, timeout=_SECONDS, allow_redirects=False
            )
        except (GoogleAuthError, RequestException):
            raise YouTubeError("YouTube could not be reached; nothing was sent") from None
        if r.status_code >= _TROUBLE:
            raise YouTubeError(f"YouTube answered {r.status_code}; nothing was sent")
        if r.status_code != requests.codes.ok:
            return _reply(r)
        place = r.headers.get("Location", "")
        if not _PLACE.fullmatch(place):  # the permission goes along with every piece
            raise YouTubeError("YouTube named a place for the file that is not one of its own; nothing was sent")
        changed = YouTubeError("the file is not the one any more that was shown; YouTube never got all of it")
        seen, start = hashlib.sha256(), 0
        try:
            with film.path.open("rb") as file:
                while piece := file.read(_PIECE):
                    check()
                    seen.update(piece)
                    end = start + len(piece)
                    last = end >= film.size
                    if last and seen.hexdigest() != film.sha256:
                        raise changed
                    r = self._piece(place, piece, start, film.size, last=last, check=check)
                    if last or r.status_code != _MORE:
                        return _reply(r)
                    start = end
        except OSError:
            raise YouTubeError("the file could not be read to its end; YouTube never got all of it") from None
        raise changed

    def _piece(
        self, place: str, piece: bytes, start: int, size: int, *, last: bool, check: Callable[[], None]
    ) -> requests.Response:
        """One piece, and if the line breaks, what is missing of it. What is sent again comes out of the memory, not out
        of the file: that one may have been changed since.

        Once the last piece was on its way and no answer came, there may be a video, whatever goes wrong after that.
        """
        end, at = start + len(piece), start
        trouble = 0
        asking = open_end = False  # asking: how far did it get?
        while trouble < _TRIES:
            was_open, open_end = open_end, open_end or (last and not asking)
            rest, part = (b"", "*") if asking else (piece[at - start :], f"{at}-{end - 1}")
            try:
                r = self._put(place, rest, f"bytes {part}/{size}")
            except YouTubeError:  # signed out meanwhile, or the store is locked
                if open_end:
                    break
                raise
            if r is not None and r.status_code < _TROUBLE:
                if r.status_code != _MORE:
                    if r.ok or not was_open:
                        return r
                    break
                at = _received(r)
                if at == end and not last:
                    return r
                if not start <= at <= end:
                    raise YouTubeError("YouTube lost a part of the file; nothing is there")
                if at < end:
                    trouble, asking = trouble + 1, False
                    continue
            trouble, asking = trouble + 1, True
            time.sleep(2 ** (trouble - 1))
            if not open_end:
                check()
        if open_end:
            raise NoAnswer("the line broke at the very end of the upload")
        raise YouTubeError("the line broke during the upload; YouTube never got all of it")

    def _put(self, place: str, data: bytes, part: str) -> requests.Response | None:
        """Nothing if the line broke."""
        headers = {"Content-Range": part}
        try:
            r: requests.Response = self._open().request(
                "PUT", place, data=data, headers=headers, timeout=_SECONDS, allow_redirects=False
            )
        except (GoogleAuthError, RequestException):
            return None
        return r


def _received(r: requests.Response) -> int:
    """How much of the file YouTube has. It says "bytes=0-99" for a hundred, and nothing for none."""
    got = re.fullmatch(r"bytes=0-(\d+)", r.headers.get("Range", ""))
    return int(got[1]) + 1 if got else 0


def _reply(r: requests.Response) -> Reply:
    try:
        data = r.json()
    except ValueError:
        data = {}
    return Reply(r.status_code, data if isinstance(data, dict) else {})
