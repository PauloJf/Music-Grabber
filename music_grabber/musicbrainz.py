"""A tiny read-only MusicBrainz client: the language of a release for Wrapped, and the reads behind open_catalog.py.

MusicBrainz asks anonymous clients for at most one request per second and a descriptive User-Agent
(https://musicbrainz.org/doc/MusicBrainz_API/Rate_Limiting); a 503 means slow down and is retried once.
"""

import time
from typing import Callable, Optional

import requests

from .listenbrainz import HEADERS
from .ratelimit import RateLimiter

API_BASE = "https://musicbrainz.org/ws/2"
limiter = RateLimiter(max_calls=1, period=1.1)


class MusicBrainzError(Exception):
    pass


class MusicBrainz:
    def __init__(self, get: Optional[Callable] = None, sleep: Callable = time.sleep, base: str = API_BASE):
        self._get, self._sleep, self.base = get or requests.get, sleep, base.rstrip("/")

    def get(self, path: str, params: Optional[dict] = None, tries: int = 2, timeout: float = 30) -> Optional[dict]:
        """One entity or search as JSON, or None when MusicBrainz has no such thing. A 502 to 504 ("busy") and a dropped
        connection are tried again. Raises MusicBrainzError when it cannot be read."""
        for attempt in range(tries):
            last = attempt == tries - 1
            limiter.acquire()
            try:
                resp = self._get(f"{self.base}/{path}", params={"fmt": "json", **(params or {})}, headers=HEADERS,
                                 timeout=timeout)
            except requests.RequestException as exc:
                if last:
                    raise MusicBrainzError(f"cannot reach MusicBrainz ({type(exc).__name__})") from None
                continue
            if resp.status_code in (502, 503, 504) and not last:
                self._sleep(2.0)
                continue
            if resp.status_code == 404:
                return None
            if resp.status_code >= 400:
                raise MusicBrainzError(f"MusicBrainz answered HTTP {resp.status_code}")
            try:
                return resp.json() or {}
            except ValueError:
                raise MusicBrainzError("MusicBrainz sent something that is not JSON") from None
        raise MusicBrainzError("MusicBrainz kept asking to slow down")

    def release_language(self, mbid: str) -> Optional[str]:
        """The ISO 639-3 code of a release's lyrics ("eng", "por"; "zxx" means no lyrics), or None when MusicBrainz
        does not say. Raises MusicBrainzError when MusicBrainz cannot be reached."""
        lang = ((self.get(f"release/{mbid}") or {}).get("text-representation") or {}).get("language")
        return str(lang) if lang else None
