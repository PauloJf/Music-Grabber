"""Play your library in the browser through your Subsonic server (Navidrome).

The web UI's player plays tracks from the library index. This module finds each file's song id on the server,
opens the server's ``stream`` for it (the API relays it, Range requests included, so seeking works) and scrobbles
plays so they count in Navidrome. The browser never sees the Subsonic credentials.

Finding a song id: first a ``search3`` for the track's title (fast, one request), then, if that names nothing
exactly, a walk of the whole library, kept for a while. Both use the playlist mirror's ``SongIndex`` rules
(same path, path suffix, ISRC, artist + title near the duration), so an ambiguous file is never played as the
wrong song.
"""

import logging
import threading
import time
from typing import Callable, Optional

import requests

from .library_opensubsonic import OpenSubsonicSource
from .mirror import SongIndex
from .subsonic import SubsonicError, auth_params, call

log = logging.getLogger(__name__)

INDEX_MIN_GAP = 60             # the full song index is rebuilt on a miss, but not more often than this
SEARCH_SONGS = 50
STREAM_HEADERS = ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges", "Last-Modified", "ETag")


class SubsonicPlayer:
    def __init__(self, url: str, *, user: str = "", password: str = "", api_key: str = "", label: str = "navidrome",
                 session=None, timeout: float = 20, clock: Callable[[], float] = time.monotonic):
        self.url, self.label = url.rstrip("/"), label
        self._auth = {"user": user, "password": password, "api_key": api_key}
        self._session, self._timeout, self._clock = session, timeout, clock
        self._ids: dict[str, str] = {}                  # library path -> song id, once found
        self._index: Optional[SongIndex] = None
        self._built = 0.0
        self._lock = threading.Lock()

    def _api(self, endpoint: str, **params) -> dict:
        return call(self.url, endpoint, params, timeout=self._timeout, session=self._session, **self._auth)

    # ── song ids ──────────────────────────────────────────────────────────────
    def song_id(self, path: str, tags: Optional[dict] = None, title: str = "") -> Optional[str]:
        """The server's song id for a library file, or None when it cannot be named exactly.
        Raises SubsonicError when the server cannot be reached."""
        if path in self._ids:
            return self._ids[path]
        sid = None
        if title:
            found = (self._api("search3", query=title, artistCount=0, albumCount=0, songCount=SEARCH_SONGS)
                     .get("searchResult3") or {}).get("song") or []
            sid = SongIndex(found).find(path, tags)
        if not sid:
            sid = self._full_index().find(path, tags)
        if sid:
            self._ids[path] = sid
        return sid

    def _full_index(self) -> SongIndex:
        """Every song on the server. Asked for only after a miss, so it is rebuilt then unless it is very recent
        (a file Navidrome has not scanned yet must not cause a walk per request)."""
        with self._lock:
            if self._index is None or self._clock() - self._built > INDEX_MIN_GAP:
                source = OpenSubsonicSource(self.url, api_key=self._auth["api_key"], user=self._auth["user"],
                                            password=self._auth["password"], timeout=self._timeout,
                                            session=self._session)
                self._index, self._built = SongIndex(source.songs()), self._clock()
            return self._index

    # ── playing ───────────────────────────────────────────────────────────────
    def open_stream(self, song_id: str, range_header: str = ""):
        """The server's audio for one song, unread (``stream=True``): the caller relays it and closes it.
        Raises SubsonicError when the server fails or answers with an error instead of audio."""
        http = self._session or requests
        params = {**auth_params(self._auth["user"], self._auth["password"], self._auth["api_key"]), "id": song_id}
        headers = {"Range": range_header} if range_header else {}
        try:
            resp = http.get(f"{self.url}/rest/stream", params=params, headers=headers, timeout=self._timeout,
                            stream=True)
        except requests.RequestException as exc:
            raise SubsonicError(f"stream: request failed ({type(exc).__name__})") from None
        kind = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if resp.status_code not in (200, 206) or kind in ("application/json", "text/xml", "application/xml", "text/html"):
            status = resp.status_code
            resp.close()
            raise SubsonicError(f"stream: the server sent no audio (HTTP {status})", status=status)
        return resp

    def lyrics(self, song_id: str) -> Optional[dict]:
        """The song's lyrics from the server (OpenSubsonic ``getLyricsBySongId``: embedded tags and .lrc files),
        as ``{'synced': bool, 'lines': [{'t': seconds or None, 'text'}]}``, synced preferred; None when it has none
        or does not offer the call. Raises SubsonicError only when the server cannot be reached."""
        try:
            got = self._api("getLyricsBySongId", id=song_id)
        except SubsonicError as exc:
            if exc.status is None and exc.code is None:
                raise
            return None                                 # not an OpenSubsonic server, or no such song
        sets = [s for s in ((got.get("lyricsList") or {}).get("structuredLyrics") or []) if s.get("line")]
        if not sets:
            return None
        best = next((s for s in sets if s.get("synced")), sets[0])
        synced = bool(best.get("synced"))
        shift = (best.get("offset") or 0) / 1000
        lines = [{"t": round(max(0.0, (ln.get("start") or 0) / 1000 - shift), 3) if synced else None,
                  "text": str(ln.get("value") or "").strip()} for ln in best["line"]]
        if not any(ln["text"] for ln in lines):
            return None
        return {"synced": synced, "lines": lines}

    def song_state(self, song_id: str) -> dict:
        """The account's star and rating for a song, and its loudness: ``{starred, rating (0-5), replay_gain}``,
        where ``replay_gain`` is OpenSubsonic's ``{track_gain, album_gain, track_peak, album_peak}`` (whichever the
        server knows) or None. Raises SubsonicError when the server fails."""
        s = self._api("getSong", id=song_id).get("song") or {}
        rg = s.get("replayGain") or {}
        gain = {k: float(rg[src]) for k, src in (("track_gain", "trackGain"), ("album_gain", "albumGain"),
                                                ("track_peak", "trackPeak"), ("album_peak", "albumPeak"))
                if isinstance(rg.get(src), (int, float)) and not isinstance(rg.get(src), bool)}
        if not any(k.endswith("_gain") for k in gain):
            gain = {}
        try:
            rating = max(0, min(5, int(s.get("userRating") or 0)))
        except (TypeError, ValueError):
            rating = 0
        return {"starred": bool(s.get("starred")), "rating": rating, "replay_gain": gain or None}

    def star(self, song_id: str, on: bool) -> None:
        self._api("star" if on else "unstar", id=song_id)

    def rate(self, song_id: str, rating: int) -> None:
        """0 clears the rating."""
        self._api("setRating", id=song_id, rating=int(rating))

    def scrobble(self, song_id: str, submission: bool) -> None:
        """``submission=False`` marks it as playing now; True records a play."""
        self._api("scrobble", id=song_id, submission="true" if submission else "false")
