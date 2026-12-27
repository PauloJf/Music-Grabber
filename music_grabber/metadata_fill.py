"""Fill a queue item's missing tags from the catalogue, just before it is downloaded: ``DeezerFill``, or ``OpenFill``
(MusicBrainz and iTunes) when Deezer's catalogue is gone. What follows holds for both.

A queue item carries only what its source knew. A Spotify playlist row is complete except
for the genre; a request from another app, or one typed by hand, may be a bare title and
artist (typos included); a track queued from a Deezer search result or an artist's top
tracks has no track number or year. Whatever is blank is filled here, so the file is
tagged and filed properly:

1. Find the song on Deezer: by its Deezer id, else its ISRC, else a search on artist +
   title that must be a confident match (``matching.confident_match``).
2. Fill blanks only; a value the item already has is never replaced. The exceptions are
   for a song found by search, where the request was free text: its title and artist take
   Deezer's spelling ("Megadeath" becomes "Megadeth").
3. Album details (track and disc number, year, cover, album artist) come only from the
   same release. A song found by ISRC may sit on another album (the original instead of a
   compilation), and its track number there would be wrong here.
4. The genre comes from the Deezer album (several are joined with "; ").

Best effort: Deezer being unreachable or not knowing the song leaves the item as it was.
"""

import logging
import threading
from typing import Optional

from . import deezer_catalog as dz
from .itunes import ItunesError
from .matching import confident_match, same_album

log = logging.getLogger(__name__)

FILLABLE = ("album", "album_artist", "isrc", "duration_ms", "track_no", "disc_no", "year",
            "cover_url", "genre")
LABELS = {"title": "title", "artist": "artist", "album": "album", "album_artist": "album artist",
          "isrc": "ISRC", "duration_ms": "duration", "track_no": "track number",
          "disc_no": "disc number", "year": "year", "cover_url": "cover", "genre": "genre"}


def missing(item: dict) -> list:
    return [k for k in FILLABLE if not item.get(k)]


def describe(changes: dict) -> str:
    return ", ".join(LABELS.get(k, k) for k in changes)


class DeezerFill:
    source = "Deezer"
    MAX_ALBUMS = 500          # cached album lookups (artist, genre, year), so an album's tracks cost one call
    SEARCH_LIMIT = 10

    def __init__(self):
        self._albums: dict = {}
        self._lock = threading.Lock()

    # Deezer answers a missing id with {"error": ...}; that is "unknown", not "unreachable".
    @staticmethod
    def _track(ref: str) -> Optional[dict]:
        d = dz._get(f"track/{ref}")
        return d if isinstance(d, dict) and d.get("id") and not d.get("error") else None

    def _album(self, album_id) -> dict:
        key = str(album_id)
        with self._lock:
            if key in self._albums:
                return self._albums[key]
        d = dz._get(f"album/{key}")
        if not isinstance(d, dict) or d.get("error") or not d.get("id"):
            out = {}
        else:
            genres = [g.get("name") for g in ((d.get("genres") or {}).get("data") or []) if g and g.get("name")]
            out = {"artist": (d.get("artist") or {}).get("name") or "", "genre": "; ".join(genres),
                   "year": dz._year(d.get("release_date") or "")}
        with self._lock:
            if len(self._albums) >= self.MAX_ALBUMS:
                self._albums.clear()
            self._albums[key] = out
        return out

    def find(self, item: dict) -> tuple[Optional[dict], str]:
        """(Deezer track, how it was found: ``id`` | ``isrc`` | ``search``), or (None, "")."""
        if item.get("dz_track_id"):
            t = self._track(str(item["dz_track_id"]))
            if t:
                return t, "id"
        isrc = (item.get("isrc") or "").strip().upper()
        if isrc:
            t = self._track(f"isrc:{isrc}")
            if t:
                return t, "isrc"
        title, artist = (item.get("title") or "").strip(), (item.get("artist") or "").strip()
        if not (title and artist):
            return None, ""
        wanted = {"title": title, "artist": artist, "duration_ms": item.get("duration_ms"),
                  "album": item.get("album") or ""}
        for r in dz._get("search", {"q": f"{artist} {title}", "limit": self.SEARCH_LIMIT}).get("data") or []:
            if not (r and r.get("id")):
                continue
            found = {"title": r.get("title") or "", "artist": (r.get("artist") or {}).get("name") or "",
                     "duration_ms": int(r.get("duration") or 0) * 1000 or None,
                     "album": (r.get("album") or {}).get("title") or ""}
            if confident_match(wanted, found):
                return self._track(str(r["id"])) or r, "search"
        return None, ""

    def fill(self, item: dict) -> dict:
        """The changes to make to ``item`` (column -> value). Raises when Deezer is unreachable."""
        t, how = self.find(item)
        if not t:
            return {}
        al = t.get("album") or {}
        album = self._album(al["id"]) if al.get("id") else {}
        changes: dict = {}

        def put(key, value):
            if value and not item.get(key):
                changes[key] = value

        if how == "search":        # free text: take the catalogue's spelling
            for key, value in (("title", t.get("title")), ("artist", (t.get("artist") or {}).get("name"))):
                if value and value != item.get(key):
                    changes[key] = value
        else:                      # found by its id: what the request left out (it may be the id alone)
            put("title", t.get("title"))
            put("artist", (t.get("artist") or {}).get("name"))
        put("isrc", (t.get("isrc") or "").upper())
        put("duration_ms", int(t.get("duration") or 0) * 1000 or None)
        if how == "id" or not item.get("album") or same_album(item.get("album"), al.get("title")):
            if not item.get("album") and al.get("title"):
                changes["album"] = al["title"]
                # The album artist was only a copy of the track artist; the release knows better
                # (a compilation's "Various Artists").
                if album.get("artist"):
                    changes["album_artist"] = album["artist"]
            elif "artist" in changes and item.get("album_artist") == item.get("artist"):
                changes["album_artist"] = album.get("artist") or changes["artist"]
            elif how == "id" and album.get("artist") and item.get("album_artist") == item.get("artist") \
                    and album["artist"] != item.get("artist") and same_album(item.get("album"), al.get("title")):
                changes["album_artist"] = album["artist"]     # a copy of the track's: a guest's song stays in the album
            put("album_artist", album.get("artist"))
            put("track_no", t.get("track_position"))
            put("disc_no", t.get("disk_number"))
            put("year", album.get("year") or dz._year(al.get("release_date") or t.get("release_date") or ""))
            put("cover_url", dz._img(al, "cover_xl", "cover_big", "cover_medium", "cover"))
        put("genre", album.get("genre"))
        return changes


class OpenFill(DeezerFill):
    """The same without Deezer. MusicBrainz knows a song by its ISRC or its id, iTunes has the album details, the genre
    and the cover. Both answers are put in Deezer's shape, so the rules above are the same ones."""

    source = "iTunes and MusicBrainz"

    def __init__(self, catalog=None):
        super().__init__()
        self._catalog = catalog

    @property
    def cat(self):
        from .catalog import shared
        return self._catalog or shared()

    def _album(self, album_id) -> dict:
        with self._lock:
            return self._albums.get(str(album_id), {})             # filled by _shape: iTunes sends it with the song

    def _shape(self, r: dict, isrc: str = "") -> dict:
        from .open_catalog import _art, itunes_track
        t = itunes_track(r)
        with self._lock:
            if len(self._albums) >= self.MAX_ALBUMS:
                self._albums.clear()
            self._albums[t["album_id"]] = {"artist": r.get("collectionArtistName") or r.get("artistName") or "",
                                           "genre": r.get("primaryGenreName") or "", "year": t["year"]}
        return {"id": t["dz_id"], "title": t["title"], "artist": {"name": t["artist"]}, "isrc": isrc,
                "duration": (t["duration_ms"] or 0) / 1000, "track_position": t["track_no"], "disk_number": t["disc_no"],
                "album": {"id": t["album_id"], "title": t["album"], "cover_xl": _art(r, 1000)}}

    @staticmethod
    def _from_mb(t: dict) -> dict:
        cover = t["cover_url"].replace("/front-250", "/front-1200")
        return {"id": t["dz_id"], "title": t["title"], "artist": {"name": t["artist"]}, "isrc": t.get("isrc") or "",
                "duration": (t["duration_ms"] or 0) / 1000,
                "album": {"id": "", "title": t["album"], "cover_xl": cover, "release_date": str(t["year"] or "")}}

    def find(self, item: dict) -> tuple[Optional[dict], str]:
        from .catalog import is_deezer
        from .open_catalog import is_itunes
        ref, isrc = str(item.get("dz_track_id") or ""), (item.get("isrc") or "").strip().upper()
        known, how = {}, ""
        if is_itunes(ref):
            row = next((r for r in self.cat._it_lookup(ref) if r.get("trackId")), None)
            if row:
                return self._shape(row, isrc or self._isrc(item)), "id"
        elif ref and not is_deezer(ref):
            known, how = self.cat.track_page(ref), "id"
        if not known and isrc:
            known, how = self.cat.track_page(f"isrc:{isrc}"), "isrc"
        title, artist = (known.get("title") or item.get("title") or "").strip(), (known.get("artist") or item.get("artist") or "").strip()
        if not (title and artist):
            return None, ""
        row, silent = None, None
        try:                                                       # a download can wait its turn at iTunes
            row = (self.cat.itunes_match(artist, title, item.get("duration_ms"), item.get("album") or "", patient=True)
                   # Yours may be from another release (a compilation): the song and its genre are the same.
                   or (self.cat.itunes_match(artist, title, item["duration_ms"], patient=True)
                       if item.get("album") and item.get("duration_ms") else None))
        except ItunesError as exc:
            silent = exc
        if row:
            # The same song, perhaps on another release: "isrc" makes fill() check the album before its numbers.
            return self._shape(row, isrc or known.get("isrc") or self._isrc(item)), "isrc" if known else "search"
        if known:
            return self._from_mb(known), how
        found = self.cat.find_song(artist, title)
        if found and confident_match({**item, "title": title, "artist": artist}, found):
            return self._from_mb(found), "search"
        if silent:
            raise silent
        return None, ""

    def _isrc(self, item: dict) -> str:
        """The ISRC MusicBrainz has for exactly this song when the lengths agree, or ""."""
        try:
            t = self.cat.find_song(item.get("artist") or "", item.get("title") or "") or {}
        except dz.CatalogError:
            return ""
        a, b = item.get("duration_ms"), t.get("duration_ms")
        return t.get("isrc") or "" if a and b and abs(a - b) <= 4000 else ""
