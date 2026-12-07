"""A tiny read-only MusicBrainz client: the language of a release, for Wrapped.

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

    def release_language(self, mbid: str) -> Optional[str]:
        """The ISO 639-3 code of a release's lyrics ("eng", "por"; "zxx" means no lyrics), or None when MusicBrainz
        does not say. Raises MusicBrainzError when MusicBrainz cannot be reached."""
        for attempt in range(2):
            limiter.acquire()
            try:
                resp = self._get(f"{self.base}/release/{mbid}", params={"fmt": "json"}, headers=HEADERS, timeout=30)
            except requests.RequestException as exc:
                raise MusicBrainzError(f"cannot reach MusicBrainz ({type(exc).__name__})") from None
            if resp.status_code == 503 and attempt == 0:
                self._sleep(2.0)
                continue
            if resp.status_code == 404:
                return None
            if resp.status_code >= 400:
                raise MusicBrainzError(f"MusicBrainz answered HTTP {resp.status_code}")
            try:
                lang = ((resp.json() or {}).get("text-representation") or {}).get("language")
            except ValueError:
                raise MusicBrainzError("MusicBrainz sent something that is not JSON") from None
            return str(lang) if lang else None
        raise MusicBrainzError("MusicBrainz kept asking to slow down")
