"""Keyless Deezer public-catalog lookups.

Deezer's public API needs no account, key or OAuth. Only the handful of endpoints the
grabber needs are carried here (a subset of BPM Tagger's integrations/deezer_catalog.py,
duplicated on purpose; docs/plans/extraction.md §1.1):

    track/{id}            ISRC / 30-s preview URL for a Deezer track id
    track/isrc:{ISRC}     the track for an ISRC (download candidate, source preview)

Module-level functions, ``requests`` with short timeouts, ``deezer_limiter.acquire()``
before every call, and log-and-return-empty on any failure.
"""

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.cookiejar import DefaultCookiePolicy
from typing import Optional

import requests

from .ratelimit import deezer_limiter

log = logging.getLogger(__name__)

_TIMEOUT = 8
_local = threading.local()
# An artist page is four calls: the last three run side by side. The limiter still paces them.
_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="deezer")


def _session() -> requests.Session:
    """This thread's session: keeping the connection open saves a TLS handshake per call. It never holds cookies."""
    s = getattr(_local, "session", None)
    if s is None:
        s = _local.session = requests.Session()
        s.cookies.set_policy(DefaultCookiePolicy(allowed_domains=[]))
    return s


class DeezerDown(Exception):
    """Not asked: Deezer's public catalogue has stopped answering (see Health)."""


class Health:
    """Whether Deezer's public catalogue answers. Deezer said it will end unauthenticated access in January 2027, and
    a closed API may refuse, vanish from DNS or hang; without this every page and download would wait for each call.

    An answer that says "not allowed" counts at once, a failed connection after three in a row. From then on calls fail
    immediately (``DeezerDown``) except for one probe after a pause that doubles from 5 minutes to 6 hours."""

    TOLERATED = 3
    PAUSE, MAX_PAUSE = 300.0, 6 * 3600.0

    def __init__(self, clock=time.monotonic):
        self._clock, self._lock = clock, threading.Lock()
        self.reset()

    def reset(self) -> None:
        self.failures, self.down, self.reason = 0, False, ""
        self._pause, self._retry_at = self.PAUSE, 0.0

    def probe_due(self) -> bool:
        return self.down and self._clock() >= self._retry_at

    def worked(self) -> None:
        if self.down:
            log.info("Deezer's public catalogue answers again")
        with self._lock:
            self.reset()

    def failed(self, reason: str, definite: bool = False) -> None:
        with self._lock:
            self.failures += 1
            self.reason = reason
            if not (self.down or definite or self.failures >= self.TOLERATED):
                return
            if not self.down:
                log.warning("Deezer's public catalogue is not answering (%s)", reason)
            else:
                self._pause = min(self._pause * 2, self.MAX_PAUSE)
            self.down, self._retry_at = True, self._clock() + self._pause


health = Health()
REFUSED = (401, 403, 404, 410, 451)      # a missing track is a 200 with an error object, so these mean the API itself
DENIED = (200, 300)                      # Deezer's own error codes for "no permission" and "invalid token"


def _get(path: str, params: Optional[dict] = None) -> dict:
    """One GET against api.deezer.com, unless it is known to be down (``DeezerDown``). Raises on HTTP error."""
    if health.down:
        raise DeezerDown(health.reason)
    return _ask(path, params)


def probe() -> bool:
    """Ask Deezer something harmless when it is time to see whether it is back. True when it answers."""
    return answers() if health.probe_due() else not health.down


def answers() -> bool:
    """Ask Deezer something harmless now, down or not."""
    try:
        _ask("infos")
        return True
    except Exception as exc:
        log.debug("Deezer does not answer: %s", exc)
        return False


def _ask(path: str, params: Optional[dict] = None) -> dict:
    try:
        d = _fetch(path, params)
    except requests.HTTPError as exc:
        code = exc.response.status_code if exc.response is not None else 0
        if code != 429:
            health.failed(f"HTTP {code}", definite=code in REFUSED)
        raise
    except (requests.RequestException, ValueError) as exc:       # ValueError: an answer that is not JSON
        health.failed(type(exc).__name__)
        raise
    err = d.get("error") if isinstance(d, dict) else None
    if isinstance(err, dict) and err.get("code") in DENIED:
        health.failed(err.get("message") or "access denied", definite=True)
        raise DeezerDown(health.reason)
    health.worked()
    return d


def _fetch(path: str, params: Optional[dict] = None) -> dict:
    """One rate-limited GET against api.deezer.com. Raises on HTTP error."""
    deezer_limiter.acquire()
    url = f"https://api.deezer.com/{path.lstrip('/')}"
    try:
        resp = _session().get(url, params=params, timeout=_TIMEOUT)
    except requests.Timeout:
        raise
    except requests.ConnectionError:             # most likely a kept connection Deezer had closed: once more, afresh
        resp = _session().get(url, params=params, timeout=_TIMEOUT)
    resp.raise_for_status()
    return resp.json() or {}


def track_isrc(dz_track_id: str) -> str:
    """The ISRC for a Deezer track id (upper-cased), "" on failure.

    Fetched lazily on enqueue only — the catalog list endpoints don't carry it."""
    if not dz_track_id:
        return ""
    try:
        d = _get(f"track/{dz_track_id}")
    except Exception as exc:
        log.debug("Deezer track ISRC lookup failed for %s: %s", dz_track_id, exc)
        return ""
    return (d.get("isrc") or "").upper()


def track_preview_url(dz_track_id: str) -> str:
    """The 30-second preview MP3 URL for a Deezer track id, "" on failure
    or when Deezer has no preview for the track.

    Same ``track/{id}`` endpoint as ``track_isrc()`` — kept separate because the
    call sites differ and both are cheap + cached upstream."""
    if not dz_track_id:
        return ""
    try:
        d = _get(f"track/{dz_track_id}")
    except Exception as exc:
        log.debug("Deezer preview lookup failed for %s: %s", dz_track_id, exc)
        return ""
    return d.get("preview") or ""


def track_detail_by_isrc(isrc: str) -> Optional[dict]:
    """The raw Deezer track object for an ISRC: {} when Deezer has no such ISRC,
    None when the lookup itself failed (network, rate limit, HTTP error).

    Unlike ``track_by_isrc`` this keeps the whole object (title, artist, album,
    duration, ``readable``), which the grabber turns into a download candidate."""
    isrc = (isrc or "").strip().upper()
    if not isrc:
        return {}
    try:
        d = _get(f"track/isrc:{isrc}")
    except Exception as exc:
        log.debug("Deezer ISRC lookup failed for %s: %s", isrc, exc)
        return None
    return d if d.get("id") and not d.get("error") else {}


def track_by_isrc(isrc: str) -> dict:
    """Resolve an ISRC to {"dz_track_id": str, "preview_url": str}; {} on failure.

    Used to preview the *source* Spotify track an inbox item is trying to fulfil —
    most Spotify-sourced items carry an ISRC."""
    if not isrc:
        return {}
    try:
        d = _get(f"track/isrc:{isrc.strip().upper()}")
    except Exception as exc:
        log.debug("Deezer ISRC lookup failed for %s: %s", isrc, exc)
        return {}
    if not d.get("id"):
        return {}
    return {"dz_track_id": str(d["id"]), "preview_url": d.get("preview") or ""}


# ── browsing (the web UI's Discover pages) ──────────────────────────────────────
# Unlike the lookups above, these raise CatalogError: a browse page should say "Deezer is
# unreachable" rather than show an empty result that looks like "no such artist".

class CatalogError(Exception):
    """Deezer could not be reached or answered with an error."""


class NotThere(CatalogError):
    """Deezer answered: it has nothing under this id (any more)."""


def _call(path: str, params: Optional[dict] = None) -> dict:
    try:
        d = _get(path, params)
    except Exception as exc:
        raise CatalogError(f"Deezer is unreachable ({type(exc).__name__})") from None
    err = d.get("error") if isinstance(d, dict) else None
    if err:
        raise (NotThere if err.get("code") == 800 else CatalogError)(err.get("message") or "Deezer returned an error")
    return d


def _year(date: str) -> Optional[int]:
    return int(date[:4]) if date and date[:4].isdigit() else None


def _img(o: dict, *keys) -> str:
    for k in keys:
        if o.get(k):
            return o[k]
    return ""


def track_view(t: dict, album: Optional[dict] = None) -> dict:
    """A Deezer track object in our shape. Deezer durations are seconds; ours are ms."""
    al = t.get("album") or album or {}
    ar = t.get("artist") or {}
    return {
        "dz_id": str(t.get("id")), "title": t.get("title") or "", "artist": ar.get("name") or "",
        "artist_id": str(ar["id"]) if ar.get("id") else "", "album": al.get("title") or "",
        "album_id": str(al["id"]) if al.get("id") else "",
        "duration_ms": int(t.get("duration") or 0) * 1000 or None,
        "preview_url": t.get("preview") or "", "cover_url": _img(al, "cover_medium", "cover_big", "cover"),
        "explicit": bool(t.get("explicit_lyrics")), "track_no": t.get("track_position"),
        "disc_no": t.get("disk_number"), "year": _year(al.get("release_date") or t.get("release_date") or ""),
    }


def artist_view(a: dict) -> dict:
    return {"dz_id": str(a.get("id")), "name": a.get("name") or "",
            "image_url": _img(a, "picture_medium", "picture_big", "picture"),
            "fans": a.get("nb_fan"), "album_count": a.get("nb_album")}


def album_view(a: dict, artist: Optional[dict] = None) -> dict:
    ar = a.get("artist") or artist or {}
    return {"dz_id": str(a.get("id")), "title": a.get("title") or "", "artist": ar.get("name") or "",
            "artist_id": str(ar["id"]) if ar.get("id") else "",
            "cover_url": _img(a, "cover_medium", "cover_big", "cover"),
            "year": _year(a.get("release_date") or ""), "release_date": a.get("release_date") or "",
            "track_count": a.get("nb_tracks"),
            "kind": a.get("record_type") or "album", "explicit": bool(a.get("explicit_lyrics"))}


def track_page(ref: str) -> dict:
    """One track in our shape, with its ISRC, by Deezer id or ``isrc:<ISRC>``. ``{}`` when Deezer has
    no such track; raises CatalogError when it could not be asked."""
    try:
        d = _get(f"track/{ref}")
    except Exception as exc:
        raise CatalogError(f"Deezer is unreachable ({type(exc).__name__})") from None
    if not isinstance(d, dict) or d.get("error") or not d.get("id"):
        return {}
    t = track_view(d)
    t["isrc"] = (d.get("isrc") or "").upper()
    return t


def search(kind: str, query: str, limit: int = 25) -> list:
    """kind: track | artist | album."""
    if kind not in ("track", "artist", "album"):
        raise CatalogError(f"cannot search for '{kind}'")
    data = _call("search" if kind == "track" else f"search/{kind}", {"q": query, "limit": limit}).get("data", [])
    shape = {"track": track_view, "artist": artist_view, "album": album_view}[kind]
    return [shape(x) for x in data if x and x.get("id")]


def artist_page(dz_id: str, top_limit: int = 10, related_limit: int = 12) -> dict:
    """Everything an artist page shows. The artist call must succeed; the rest degrades to empty."""
    info = artist_view(_call(f"artist/{dz_id}"))
    def part(fn, *a):
        try:
            return fn(*a)
        except CatalogError:
            return []
    def top():
        return [track_view(x) for x in _call(f"artist/{dz_id}/top", {"limit": top_limit}).get("data", []) if x and x.get("id")]
    jobs = {"top": _pool.submit(part, top), "albums": _pool.submit(part, artist_albums, dz_id),
            "related": _pool.submit(part, artist_related, dz_id, related_limit)}
    return {"artist": info, **{k: job.result() for k, job in jobs.items()}}


def album_length(dz_id: str) -> Optional[int]:
    """How many tracks an album has."""
    return _call(f"album/{dz_id}").get("nb_tracks") or None


ALBUM_TRACKS = 1000            # as many tracks of one album as are ever read


def _album_tracks(dz_id: str, album: dict) -> list:
    """An album's tracks with their place on it. The album itself comes with its first 25 at most, and without a disc or
    track number; its track list has them all, so the short one only does when it is whole and the list can't be had."""
    short = [t for t in (album.get("tracks") or {}).get("data", []) if t and t.get("id")]
    full: list = []
    try:
        while len(full) < ALBUM_TRACKS:
            page = _call(f"album/{dz_id}/tracks", {"limit": 500, "index": len(full)})
            rows = [t for t in page.get("data", []) if t and t.get("id")]
            full += rows
            if not rows or len(full) >= (page.get("total") or 0):
                return full or short
        return full
    except CatalogError:
        if len(short) < (album.get("nb_tracks") or 0):
            raise                                 # half an album would look like the whole
        return short


def album_page(dz_id: str) -> dict:
    d = _call(f"album/{dz_id}")
    album = album_view(d)
    tracks = [track_view(t, album={"id": d.get("id"), "title": d.get("title"), "cover_medium": d.get("cover_medium"),
                                    "release_date": d.get("release_date")})
              for t in _album_tracks(dz_id, d)]
    for i, t in enumerate(tracks, 1):
        t["track_no"] = t["track_no"] or i
        t["artist"] = t["artist"] or album["artist"]
        t["album_artist"] = album["artist"]
    return {"album": album, "tracks": tracks}


def artist_albums(dz_id: str, limit: int = 100) -> list:
    """An artist's albums, singles and EPs with their release dates. Deezer does not promise an
    order, so an artist with more than ``limit`` releases is read from both ends."""
    first = _call(f"artist/{dz_id}/albums", {"limit": limit})
    data = list(first.get("data", []))
    total = first.get("total") or 0
    if total > len(data):
        data += _call(f"artist/{dz_id}/albums", {"limit": limit, "index": max(0, total - limit)}).get("data", [])
    seen, out = set(), []
    for x in data:
        if x and x.get("id") and x["id"] not in seen:
            seen.add(x["id"])
            out.append(album_view(x))
    return out


def artist_radio(dz_id: str) -> list:
    """Deezer's mix of songs around an artist: its own and similar artists'."""
    return [track_view(x) for x in _call(f"artist/{dz_id}/radio").get("data", []) if x and x.get("id")]


def artist_info(dz_id: str) -> dict:
    """One artist in our shape (name, photo, fans)."""
    return artist_view(_call(f"artist/{dz_id}"))


def artist_related(dz_id: str, limit: int = 12) -> list:
    """Deezer's "fans also like" list for an artist, most related first."""
    return [artist_view(x) for x in _call(f"artist/{dz_id}/related", {"limit": limit}).get("data", []) if x and x.get("id")]
