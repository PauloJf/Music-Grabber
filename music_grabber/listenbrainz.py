"""A read-only ListenBrainz client: a user's listens and the years they listened in.

Only public endpoints (GETs, and the metadata POST, which reads), so no token: ListenBrainz listens are public. The API asks every client to
stay at one call per second and to send a descriptive User-Agent; a 429 is waited out (``X-RateLimit-Reset-In``)
and retried a few times. https://listenbrainz.readthedocs.io/en/latest/users/api/
"""

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional
from urllib.parse import quote

import requests

from .config import __version__
from .ratelimit import RateLimiter

log = logging.getLogger(__name__)

API_BASE = "https://api.listenbrainz.org"
PAGE = 1000                                  # MAX_ITEMS_PER_GET
METADATA_BATCH = 500                         # recording MBIDs per metadata POST (the API takes up to 1000)
HEADERS = {"User-Agent": f"Music-Grabber/{__version__} ( https://github.com/PauloJf/Music-Grabber )"}
limiter = RateLimiter(max_calls=1, period=1.0)
MAX_USER = 64
JSPF = "https://musicbrainz.org/doc/jspf#playlist"


class ListenBrainzError(Exception):
    """ListenBrainz could not be read. ``not_found`` is True when the user does not exist."""

    def __init__(self, message: str, not_found: bool = False):
        super().__init__(message)
        self.not_found = not_found


def clean_user(name) -> str:
    """A ListenBrainz (MusicBrainz) user name as typed, trimmed; '' when it cannot be one."""
    name = str(name or "").strip()
    if len(name) > MAX_USER or any(c in name for c in "/?#\\") or any(ord(c) < 32 for c in name):
        return ""
    return name


def caa_url(caa_release_mbid: Optional[str], caa_id) -> str:
    """The 250 px Cover Art Archive thumbnail for a mapped listen, or ''."""
    if not caa_release_mbid or not caa_id:
        return ""
    return f"https://coverartarchive.org/release/{caa_release_mbid}/{caa_id}-250.jpg"


def flatten(listen: dict) -> dict:
    """One API listen to the flat row the cache stores."""
    tm = listen.get("track_metadata") or {}
    info = tm.get("additional_info") or {}
    mapping = tm.get("mbid_mapping") or {}
    duration = info.get("duration_ms")
    if not isinstance(duration, (int, float)) and isinstance(info.get("duration"), (int, float)):
        duration = info["duration"] * 1000
    mapped = [a for a in mapping.get("artists") or [] if a.get("artist_credit_name")]
    credits = [a["artist_credit_name"] for a in mapped]
    mbids = [str(a.get("artist_mbid") or "") for a in mapped]
    return {
        "listened_at": int(listen.get("listened_at") or 0),
        "msid": str(listen.get("recording_msid") or ""),
        "artist": str(tm.get("artist_name") or "").strip(),
        "title": str(tm.get("track_name") or "").strip(),
        "release": str(tm.get("release_name") or "").strip(),
        "credits": "\x1f".join(credits),
        "artist_mbids": "\x1f".join(mbids),                # one per credit, '' when unmapped
        "duration_ms": int(duration) if isinstance(duration, (int, float)) and duration > 0 else None,
        "isrc": str(info.get("isrc") or "").strip().upper(),
        "recording_mbid": str(mapping.get("recording_mbid") or info.get("recording_mbid") or ""),
        "cover_url": caa_url(mapping.get("caa_release_mbid"), mapping.get("caa_id")),
    }


class ListenBrainz:
    def __init__(self, get: Optional[Callable] = None, sleep: Callable = time.sleep, base: str = API_BASE,
                 post: Optional[Callable] = None):
        self._get = get or requests.get
        self._post = post or requests.post
        self._sleep = sleep
        self.base = base.rstrip("/")

    def _call(self, path: str, params: Optional[dict] = None, body: Optional[dict] = None) -> Optional[dict]:
        """The JSON body, or None for 204 (statistics not calculated yet). ``body`` makes it a POST."""
        for attempt in range(4):
            limiter.acquire()
            try:
                if body is not None:
                    resp = self._post(f"{self.base}{path}", json=body, headers=HEADERS, timeout=60)
                else:
                    resp = self._get(f"{self.base}{path}", params=params or {}, headers=HEADERS, timeout=30)
            except requests.RequestException as exc:
                raise ListenBrainzError(f"cannot reach ListenBrainz ({type(exc).__name__})") from None
            if resp.status_code == 429 and attempt < 3:
                try:
                    wait = float(resp.headers.get("X-RateLimit-Reset-In") or 5)
                except ValueError:
                    wait = 5.0
                self._sleep(min(max(wait, 1.0), 60.0))
                continue
            if resp.status_code == 204:
                return None
            if resp.status_code == 404:
                raise ListenBrainzError("ListenBrainz has no such user", not_found=True)
            if resp.status_code >= 400:
                raise ListenBrainzError(f"ListenBrainz answered HTTP {resp.status_code}")
            try:
                return resp.json()
            except ValueError:
                raise ListenBrainzError("ListenBrainz sent something that is not JSON") from None
        raise ListenBrainzError("ListenBrainz kept asking to slow down; try again in a minute")

    def listens(self, user: str, max_ts: int, count: int = PAGE) -> list[dict]:
        """Up to ``count`` listens strictly before ``max_ts``, newest first, flattened."""
        data = self._call(f"/1/user/{quote(user, safe='')}/listens", {"max_ts": int(max_ts), "count": count}) or {}
        return [flatten(x) for x in (data.get("payload") or {}).get("listens") or []]

    def listen_years(self, user: str, tz) -> Optional[list[int]]:
        """Years with at least one listen (from the all-time listening-activity statistic, in ``tz``),
        or None while ListenBrainz has not calculated it."""
        data = self._call(f"/1/stats/user/{quote(user, safe='')}/listening-activity", {"range": "all_time"})
        if data is None:
            return None
        years = set()
        for row in (data.get("payload") or {}).get("listening_activity") or []:
            if (row.get("listen_count") or 0) > 0 and row.get("from_ts") is not None:
                # from_ts is midnight UTC on 1 January; noon on that day lands in the right year in any zone.
                years.add(datetime.fromtimestamp(int(row["from_ts"]) + 12 * 3600, tz).year)
        return sorted(years)

    def similar_users(self, user: str) -> list[dict]:
        """ListenBrainz's own taste neighbours: [{user_name, similarity 0..1}], most similar first."""
        data = self._call(f"/1/user/{quote(user, safe='')}/similar-users") or {}
        rows = data.get("payload") or []
        return sorted(({"user_name": str(r.get("user_name") or ""), "similarity": float(r.get("similarity") or 0)}
                       for r in rows if isinstance(r, dict) and r.get("user_name")), key=lambda r: -r["similarity"])

    def artist_listeners(self, artist_mbid: str, range_: str) -> Optional[dict]:
        """An artist's top listeners for a statistics range, or None while it is not calculated:
        {listeners: [{user_name, listen_count}], total_listen_count, total_user_count}."""
        data = self._call(f"/1/stats/artist/{quote(artist_mbid, safe='')}/listeners", {"range": range_})
        return (data or {}).get("payload") if data else None

    def artist_radio(self, artist_mbid: str, artists: int = 12, per_artist: int = 8) -> dict:
        """{similar artist's MBID: [{recording_mbid, similar_artist_name, ...}]}, the artist itself included."""
        data = self._call(f"/1/lb-radio/artist/{quote(artist_mbid, safe='')}", {
            "mode": "easy", "max_similar_artists": artists, "max_recordings_per_artist": per_artist,
            "pop_begin": 0, "pop_end": 100})
        return data if isinstance(data, dict) else {}

    def top_recordings(self, artist_mbid: str) -> list[dict]:
        """An artist's most listened recordings, the most popular first."""
        data = self._call(f"/1/popularity/top-recordings-for-artist/{quote(artist_mbid, safe='')}")
        return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []

    def recording_metadata(self, mbids: list[str]) -> dict:
        """{recording MBID: metadata} with the artist (and their area), genre tags and the release (and its year),
        in batches. MBIDs ListenBrainz does not know are simply absent."""
        out: dict = {}
        mbids = [m for m in dict.fromkeys(mbids) if m]
        for i in range(0, len(mbids), METADATA_BATCH):
            data = self._call("/1/metadata/recording/", body={"recording_mbids": mbids[i:i + METADATA_BATCH],
                                                               "inc": "artist tag release"})
            if isinstance(data, dict):
                out.update({k: v for k, v in data.items() if isinstance(v, dict)})
        return out

    def recommended(self, user: str, max_age_days: int = 21, limit: int = 50) -> list[dict]:
        """Songs ListenBrainz thinks the user would like and has not heard: [{artist, title}]. Its latest "Weekly
        Exploration" playlist when there is a recent one, else its raw recommendations that were never listened to.
        Empty for a user it has not worked out yet."""
        who = quote(user, safe="")
        data = self._call(f"/1/user/{who}/playlists/createdfor", {"count": 25}) or {}
        oldest = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).isoformat()
        for p in (x.get("playlist") or {} for x in data.get("playlists") or []):
            meta = ((p.get("extension") or {}).get(JSPF) or {}).get("additional_metadata") or {}
            mbid = str(p.get("identifier") or "").rstrip("/").rsplit("/", 1)[-1]
            if (meta.get("algorithm_metadata") or {}).get("source_patch") == "weekly-exploration" \
                    and str(p.get("date") or "") >= oldest and mbid:
                tracks = ((self._call(f"/1/playlist/{quote(mbid, safe='')}") or {}).get("playlist") or {}).get("track") or []
                found = [{"artist": str(t.get("creator") or ""), "title": str(t.get("title") or "")} for t in tracks]
                if found:
                    return [t for t in found if t["artist"] and t["title"]][:limit]
        data = self._call(f"/1/cf/recommendation/user/{who}/recording", {"count": 1000}) or {}
        ids = [m["recording_mbid"] for m in (data.get("payload") or {}).get("mbids") or []
               if m.get("recording_mbid") and not m.get("latest_listened_at")][:limit]
        meta = self.recording_metadata(ids) if ids else {}
        out = [{"artist": str(((meta.get(i) or {}).get("artist") or {}).get("name") or ""),
                "title": str(((meta.get(i) or {}).get("recording") or {}).get("name") or "")} for i in ids]
        return [t for t in out if t["artist"] and t["title"]]

    def user_recordings(self, user: str, range_: str, count: int = 100) -> Optional[list[dict]]:
        """A user's most played recordings for a statistics range, or None while it is not calculated."""
        data = self._call(f"/1/stats/user/{quote(user, safe='')}/recordings", {"range": range_, "count": count})
        return ((data or {}).get("payload") or {}).get("recordings") if data else None
