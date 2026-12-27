"""A minimal OpenSubsonic client: just enough for the library index and the Navidrome hook.

Works against BPM Tagger's optional Subsonic API (``SUBSONIC_ENABLED``) and against
Navidrome itself. Auth is either an OpenSubsonic API key or the classic salted token
(``u`` + ``t`` + ``s``); the two are never combined.

Error messages never include the request URL or parameters, which carry the credential.
"""

import hashlib
import json
import logging
import secrets
import time
from typing import Optional
from urllib.parse import urljoin, urlsplit

import requests

from .urls import real_url

log = logging.getLogger(__name__)

API_VERSION = "1.16.1"
CLIENT_NAME = "music-grabber"
# An answer is held in memory, and an account may name its own server: no more than this much of it, nor for longer.
MAX_ANSWER_BYTES = 32 * 1024 * 1024
MAX_ANSWER_SECONDS = 90


class SubsonicError(Exception):
    """The server was unreachable or answered with an error. ``status`` is the HTTP
    status when there was one."""

    def __init__(self, message: str, status: Optional[int] = None, code: Optional[int] = None):
        super().__init__(message)
        self.status, self.code = status, code


def auth_params(user: str = "", password: str = "", api_key: str = "") -> dict:
    params = {"v": API_VERSION, "c": CLIENT_NAME, "f": "json"}
    if api_key:
        params["apiKey"] = api_key
    else:
        salt = secrets.token_hex(6)
        params.update(u=user, t=hashlib.md5((password + salt).encode(), usedforsecurity=False).hexdigest(), s=salt)
    return params


def has_credentials(user: str = "", password: str = "", api_key: str = "") -> bool:
    return bool(api_key or (user and password))


def get(http, url: str, *, params: Optional[dict] = None, **kwargs):
    """``http.get`` that follows a redirect only within the same host (http to https, a trailing slash). Every account
    may name its own server, and we hand back what it answers: it must not be able to point us at another machine."""
    url = real_url(url)
    for _ in range(4):
        resp = http.get(url, params=params, allow_redirects=False, **kwargs)
        where = resp.headers.get("Location") if resp.status_code in (301, 302, 303, 307, 308) else None
        if not where:
            return resp
        resp.close()
        target = real_url(urljoin(url, where))
        if urlsplit(target).scheme not in ("http", "https") or urlsplit(target).hostname != urlsplit(url).hostname:
            raise SubsonicError("the server redirects to another address; use that address as its URL")
        url, params = target, None                       # a redirect repeats the query it wants
    raise SubsonicError("the server redirects too many times")


def _read(resp) -> bytes:
    """The whole answer, refusing one that is too large or drips in too slowly."""
    data, end = bytearray(), time.monotonic() + MAX_ANSWER_SECONDS
    for chunk in resp.iter_content(64 * 1024):
        data += chunk
        if len(data) > MAX_ANSWER_BYTES or time.monotonic() > end:
            raise SubsonicError("the server's answer is too long")
    return bytes(data)


def call(base_url: str, endpoint: str, params: Optional[dict] = None, *, user: str = "",
         password: str = "", api_key: str = "", timeout: float = 20, session=None) -> dict:
    """GET ``{base_url}/rest/{endpoint}`` and return the inner ``subsonic-response``.
    Raises SubsonicError on a network failure, HTTP error or a ``status != ok`` reply."""
    http = session or requests
    q = {**auth_params(user, password, api_key), **(params or {})}
    try:
        resp = get(http, f"{base_url.rstrip('/')}/rest/{endpoint}", params=q, timeout=timeout, stream=True)
        try:
            raw = _read(resp) if resp.status_code == 200 else b""
        finally:
            resp.close()
    except requests.RequestException as exc:
        raise SubsonicError(f"{endpoint}: request failed ({type(exc).__name__})") from None
    if resp.status_code != 200:
        raise SubsonicError(f"{endpoint}: HTTP {resp.status_code}", status=resp.status_code)
    try:
        inner = (json.loads(raw) or {}).get("subsonic-response") or {}
        if not isinstance(inner, dict):
            raise ValueError
    except (ValueError, AttributeError, RecursionError):
        raise SubsonicError(f"{endpoint}: not a Subsonic JSON response") from None
    if inner.get("status") != "ok":
        err = inner.get("error") or {}
        raise SubsonicError(f"{endpoint}: {err.get('message') or 'error response'}",
                            code=err.get("code"))
    return inner
