"""A tiny client for Apple's iTunes Search API: songs and albums with covers and 30-second previews. No key.

Apple allows about 20 calls a minute and answers 403 beyond that (https://performance-partners.apple.com/search-api).
A page view never waits for a free slot: it gets ``ItunesError`` and falls back to MusicBrainz. A background caller
passes ``patient=True`` and waits its turn. After a 403 or 429 nothing is asked for a minute.
"""

import time
from typing import Callable, Optional

import requests

from .listenbrainz import HEADERS
from .ratelimit import RateLimiter

API_BASE = "https://itunes.apple.com"
COOL_DOWN = 60.0
limiter = RateLimiter(max_calls=18, period=60.0)


class ItunesError(Exception):
    pass


class Itunes:
    def __init__(self, get: Optional[Callable] = None, country: str = "US", clock: Callable = time.monotonic):
        self._get, self.country, self._clock = get or requests.get, (country or "US").upper(), clock
        self._quiet_until = 0.0

    def _call(self, path: str, params: dict, patient: bool = False) -> list[dict]:
        if self._clock() < self._quiet_until:
            raise ItunesError("iTunes asked to slow down")
        if patient:
            limiter.acquire()
        elif not limiter.try_acquire():
            raise ItunesError("too many iTunes searches this minute")
        try:
            resp = self._get(f"{API_BASE}/{path}", params={"country": self.country, **params}, headers=HEADERS, timeout=10)
        except requests.RequestException as exc:
            raise ItunesError(f"cannot reach iTunes ({type(exc).__name__})") from None
        if resp.status_code in (403, 429):
            self._quiet_until = self._clock() + COOL_DOWN
            raise ItunesError("iTunes asked to slow down")
        if resp.status_code >= 400:
            raise ItunesError(f"iTunes answered HTTP {resp.status_code}")
        try:
            rows = (resp.json() or {}).get("results")
        except ValueError:
            raise ItunesError("iTunes sent something that is not JSON") from None
        return [r for r in rows or [] if isinstance(r, dict)]

    def search(self, entity: str, term: str, limit: int = 25, patient: bool = False) -> list[dict]:
        """entity: song | album | musicArtist."""
        return self._call("search", {"term": term, "media": "music", "entity": entity, "limit": limit}, patient)

    def lookup(self, item_id: str, entity: str = "", limit: int = 200, patient: bool = False) -> list[dict]:
        """An artist, album or song by its id, followed by its albums or songs when ``entity`` is given."""
        params = {"id": item_id, **({"entity": entity, "limit": limit} if entity else {})}
        return self._call("lookup", params, patient)
