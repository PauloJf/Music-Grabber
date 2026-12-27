"""Which catalogue answers: Deezer's public one, or the open one (open_catalog.py) when Deezer's is gone.

``CATALOG`` (also a Setting) is ``auto`` (the default), ``deezer`` or ``open``. On ``auto``:

* Deezer answers while it can. When it stops (deezer_catalog.Health) pages and downloads use the open catalogue at
  once, and go back when Deezer does. The background pass waits instead: a short outage must not rewrite ids.
* After a day without an answer, while MusicBrainz can be reached (so it is not this server's own connection), Deezer
  counts as **closed** for good. The background pass then moves the stored artists over (id_bridge.py). Choosing
  ``deezer`` in Settings undoes the verdict.

An id tells where it belongs (see open_catalog.py), so ids of both kinds can be asked for at any time; a Deezer id is
translated when Deezer cannot be asked.
"""

import logging
import threading
import time
from datetime import datetime, timezone
from typing import Optional

from . import deezer_catalog as dc
from .deezer_catalog import CatalogError
from .itunes import Itunes
from .open_catalog import OpenCatalog, is_itunes, is_mbid
from .text import normalize_artist

log = logging.getLogger(__name__)

MODES = ("auto", "deezer", "open")
CLOSED_AFTER = 24 * 3600
DOWN_SINCE, CLOSED = "deezer_down_since", "deezer_closed_at"      # app_counters keys

_shared: Optional[OpenCatalog] = None
_probing = threading.Lock()


def shared(config: Optional[dict] = None) -> OpenCatalog:
    """One OpenCatalog for the process: its answers and the services' rate limits are shared."""
    global _shared
    if _shared is None:
        _shared = OpenCatalog(itunes=Itunes(country=(config or {}).get("itunes_country") or "US"))
    return _shared


def use(cat: Optional[OpenCatalog]) -> None:
    """Replace the shared open catalogue (tests)."""
    global _shared
    _shared = cat


def is_deezer(ref) -> bool:
    ref = str(ref or "")
    return ref.isascii() and ref.isdigit()


def valid_id(ref) -> bool:
    return is_deezer(ref) or is_mbid(ref) or is_itunes(ref)


def _probe_quietly() -> None:
    """See in the background whether Deezer is back: whoever is waiting for a page is not made to wait for it."""
    if not _probing.acquire(blocking=False):
        return

    def run():
        try:
            dc.probe()
        finally:
            _probing.release()
    threading.Thread(target=run, daemon=True, name="deezer-probe").start()


class Catalog:
    def __init__(self, config: dict, db=None, background: bool = False):
        self.config, self.db, self.background = config, db, background

    @property
    def open(self) -> OpenCatalog:
        return shared(self.config)

    @property
    def mode(self) -> str:
        mode = str(self.config.get("catalog") or "auto").lower()
        return mode if mode in MODES else "auto"

    def closed(self) -> bool:
        return bool(self.db is not None and self.db.counter(CLOSED))

    def open_now(self) -> bool:
        """Whether the open catalogue answers in Deezer's place."""
        if self.mode != "auto":
            return self.mode == "open"
        if self.closed():
            return True
        if self.background or not dc.health.down:
            return False
        if dc.health.probe_due():
            _probe_quietly()
        return True

    def usable(self, ref) -> bool:
        """Whether an id can be asked about without translating it first."""
        return bool(ref) and not (is_deezer(ref) and self.open_now())

    def status(self) -> dict:
        """For the UI: what is answering, and how Deezer is (ok, down or closed)."""
        closed = self.mode == "auto" and self.closed()
        since = self.db.counter(CLOSED if closed else DOWN_SINCE) if self.db is not None else 0
        state = "closed" if closed else "down" if dc.health.down else "ok"
        return {"mode": self.mode, "active": "open" if self.open_now() else "deezer", "deezer": state,
                "since": datetime.fromtimestamp(since, timezone.utc).isoformat() if since and state != "ok" else None}

    def tick(self, now: Optional[float] = None) -> None:
        """Now and then, from the background thread: note how long Deezer has been silent and decide it is closed."""
        if self.db is None:
            return
        if self.mode == "deezer":
            self.db.set_counter(CLOSED, 0)
            self.db.set_counter(DOWN_SINCE, 0)
            return
        since = self.db.counter(DOWN_SINCE)
        if self.mode != "auto" or self.closed() or not (since or dc.health.down):
            return
        if not dc.health.down or dc.health.probe_due():
            if dc.answers():
                self.db.set_counter(DOWN_SINCE, 0)
                return
        now = int(time.time() if now is None else now)
        if not since:
            self.db.set_counter(DOWN_SINCE, now)
        elif now - since >= CLOSED_AFTER and self._others_answer():
            log.warning("Deezer's public catalogue has not answered for a day: using MusicBrainz, ListenBrainz and iTunes "
                        "from now on (CATALOG=deezer goes back)")
            self.db.set_counter(CLOSED, now)

    def _others_answer(self) -> bool:
        try:
            return bool(self.open.mb.get("artist/056e4f3e-d505-4dad-8ec1-d04f521cbb56"))
        except Exception:
            return False

    # ── ids ───────────────────────────────────────────────────────────────────
    def _artist_ref(self, ref: str) -> str:
        """The id to ask the open catalogue for. A Deezer id is translated: what was saved beside it, else
        MusicBrainz's link to that Deezer page, else the artist's name when only one artist has it."""
        if not is_deezer(ref):
            return ref
        row = (self.db.catalog_id("artist", ref) if self.db is not None else None) or {}
        if row.get("mbid"):
            return row["mbid"]
        name = row.get("name") or (self.db.artist_name_of(ref) if self.db is not None else "")
        mbid, _, _ = self.open.match_artist(name, (), ref) if name else (*(self.open.artist_of_deezer(ref) or (None, ""))[:1], 0, "")
        if not mbid:
            raise CatalogError("Deezer's catalogue can't be reached and this artist isn't known elsewhere. Search for the name")
        if self.db is not None:
            self.db.save_catalog_id("artist", ref, mbid=mbid, name=name)
        return mbid

    def _album_ref(self, ref: str) -> str:
        if not is_deezer(ref):
            return ref
        known = self.db.album_known(ref) if self.db is not None else None
        found = self.open.find_album(known["artist_name"], known["title"]) if known else None
        if not found:
            raise CatalogError("Deezer's catalogue can't be reached and this album isn't known elsewhere. Search for the title")
        return found["dz_id"]

    # ── what the pages and the background pass ask ────────────────────────────
    def _ask_open(self, ref) -> bool:
        return not is_deezer(ref) or self.open_now()

    def search(self, kind: str, query: str, limit: int = 25) -> list:
        if self.open_now():
            return self.open.search(kind, query, limit)
        try:
            return dc.search(kind, query, limit)
        except CatalogError:
            if self.mode != "auto" or self.background or not dc.health.failures:
                raise
            return self.open.search(kind, query, limit)      # not yet counted as down, but nobody has to see an error

    def artist_page(self, ref: str) -> dict:
        return self.open.artist_page(self._artist_ref(ref)) if self._ask_open(ref) else dc.artist_page(ref)

    def artist_info(self, ref: str) -> dict:
        return self.open.artist_info(self._artist_ref(ref)) if self._ask_open(ref) else dc.artist_info(ref)

    def artist_albums(self, ref: str) -> list:
        return self.open.artist_albums(self._artist_ref(ref)) if self._ask_open(ref) else dc.artist_albums(ref)

    def artist_related(self, ref: str) -> list:
        return self.open.artist_related(self._artist_ref(ref)) if self._ask_open(ref) else dc.artist_related(ref)

    def artist_radio(self, ref: str) -> list:
        return self.open.artist_radio(self._artist_ref(ref)) if self._ask_open(ref) else dc.artist_radio(ref)

    def album_page(self, ref: str) -> dict:
        return self.open.album_page(self._album_ref(ref)) if self._ask_open(ref) else dc.album_page(ref)

    def album_length(self, ref: str) -> Optional[int]:
        """How many tracks a Deezer album has, when Deezer can be asked."""
        return None if self._ask_open(ref) else dc.album_length(ref)

    def track_page(self, ref: str) -> dict:
        """One song by id or ``isrc:<ISRC>``; ``{}`` when the catalogue does not have it."""
        by_isrc = ref.startswith("isrc:")
        if not (self.open_now() if by_isrc else self._ask_open(ref)):
            return dc.track_page(ref)
        if is_deezer(ref):                          # only what was saved beside it while Deezer answered
            isrc = ((self.db.catalog_id("track", ref) if self.db is not None else None) or {}).get("isrc")
            return self.open.track_page(f"isrc:{isrc}") if isrc else {}
        return self.open.track_page(ref)

    def track_isrc(self, ref: str) -> str:
        """The ISRC for a Deezer track id. Other ids: "" (asking would hold up a request for a second per song; the tag
        fill finds the ISRC before the download)."""
        return dc.track_isrc(ref) if not self._ask_open(ref) else ""

    def track_preview_url(self, ref: str) -> str:
        if not self._ask_open(ref):
            return dc.track_preview_url(ref)
        return self.open.track_preview_url(ref) if not is_deezer(ref) else ""

    def original_preview(self, item: dict) -> str:
        """A preview of the song a queue item (or a candidate) names: by ISRC on Deezer, by name on iTunes."""
        if self.open_now():
            return self.open.preview(item.get("artist") or "", item.get("title") or "", item.get("duration_ms"))
        return dc.track_by_isrc(item.get("isrc") or "").get("preview_url", "") if item.get("isrc") else ""

    def track_detail_by_isrc(self, isrc: str) -> Optional[dict]:
        """{} for an unknown ISRC, None when it could not be asked, else {id, title, artist: {id, name}, album: {id, title}}."""
        if not self.open_now():
            return dc.track_detail_by_isrc(isrc)
        try:
            t = self.open.track_page(f"isrc:{isrc}")
        except CatalogError:
            return None
        return {"id": t["dz_id"], "title": t["title"], "artist": {"id": t["artist_id"], "name": t["artist"]},
                "album": {"id": t["album_id"], "title": t["album"]}} if t else {}

    def match_artist(self, cand: dict) -> tuple[Optional[str], float, str, str]:
        """(artist id | None, confidence, how, photo url) for one of your artists: {norm, name, isrcs}."""
        if self.open_now():
            return (*self.open.match_artist(cand["name"], cand["isrcs"]), "")
        norm = cand["norm"]
        for isrc in cand["isrcs"]:
            d = dc.track_detail_by_isrc(isrc)
            artist = (d or {}).get("artist") or {}
            if artist.get("id") and normalize_artist(artist.get("name")) == norm:
                return str(artist["id"]), 1.0, "isrc", artist.get("picture_medium") or artist.get("picture") or ""
        hits = [h for h in dc.search("artist", cand["name"], limit=5) if normalize_artist(h["name"]) == norm]
        if hits:
            best = max(hits, key=lambda h: h.get("fans") or 0)
            return best["dz_id"], 0.8, "name", best.get("image_url") or ""
        return None, 0.0, "none", ""

    def find_song(self, want: dict) -> Optional[dict]:
        """The catalogue's song with exactly this artist and title, or None."""
        from .taste import same_song
        if self.open_now():
            return self.open.find_song(want["artist"], want["title"])
        return same_song(want, dc.search("track", f"{want['artist']} {want['title']}", limit=5))
