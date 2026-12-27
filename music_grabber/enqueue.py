"""Source-agnostic grab enqueue.

`enqueue_grab` (db.py) dedupes on ``spotify_track_id``. A track from a non-Spotify
source — a missing Navidrome playlist track, a Deezer suggestion — carries no
Spotify id, so we need to enrich it before queuing:

  1. When Spotify is connected, adopt a confident (>=0.9) search match's
     spotify_track_id + ISRC (+ album_artist / track_no / disc_no / year) → gives
     full sid-based dedupe and better provider matching.
  2. Else, if a Deezer track id is known, fall back to its ISRC.
  3. Hand off to ``enqueue_grab``, which dedupes on the sid when present and on a
     normalized (title, artist) key otherwise.

This is the logic ``suggestions.py::queue_suggestion`` grew first; extracting it here
lets the "queue missing in grabber" playlist action reuse it verbatim rather than
inventing a second mechanism. The adopted sid lives only on the grab_queue item — we
deliberately do NOT write it back onto the playlist_tracks row (the next sync would
null it; see the design doc §8).
"""

import logging
from typing import Optional

from .matching import confident_match, same_album, two_places

log = logging.getLogger(__name__)


def enqueue_track(db, grabber, meta: dict, *, playlist_track_id: Optional[int] = None,
                  dz_track_id: str = "") -> Optional[int]:
    """Enrich + enqueue one track. ``meta`` needs at least title/artist (album,
    album_artist, duration_ms, cover_url, isrc are used when present). ``grabber`` may
    be None (skips Spotify adoption). Returns the new queue-item id, or None if the
    track was already queued (deduped)."""
    meta = dict(meta)
    if playlist_track_id is not None:
        meta["playlist_track_id"] = playlist_track_id
    if dz_track_id:
        meta["dz_track_id"] = str(dz_track_id)   # lets the worker read the exact Deezer track's tags
    meta.setdefault("isrc", "")
    meta.setdefault("album_artist", meta.get("artist") or "")

    # A track that already carries a Spotify id (a Spotify-sourced playlist row) needs
    # no search-and-adopt — it's already dedupe-ready. Only non-Spotify tracks search.
    adopted = bool(meta.get("spotify_track_id"))
    client = getattr(grabber, "client", None) if grabber else None
    try:
        if not adopted and client is not None and client.is_connected() \
                and (meta.get("artist") or meta.get("title")):
            query = f"{meta.get('artist') or ''} {meta.get('title') or ''}".strip()
            best = None
            for r in client.search_tracks(query, limit=5):
                if confident_match(meta, r) and not two_places(meta, r):
                    best = r
                    break
            if best:
                _adopt(meta, best)
                adopted = True
    except Exception as exc:  # never fail the enqueue on a best-effort lookup
        log.debug("Spotify enrichment failed for enqueue: %s", exc)

    if not adopted and dz_track_id and not meta.get("isrc"):
        try:
            from .catalog import Catalog
            meta["isrc"] = Catalog(getattr(grabber, "config", None) or {}, db).track_isrc(str(dz_track_id))
        except Exception as exc:
            log.debug("Deezer ISRC lookup failed for %s: %s", dz_track_id, exc)

    return db.enqueue_grab(meta)


def _adopt(meta: dict, found: dict) -> None:
    """Take a confident Spotify match's id, and fill the request's blanks from it. A value the
    request already has is kept: the match may be the same recording on another release (the
    original album instead of the compilation that was asked for), whose track number and year
    would be wrong here. So album details are taken only when the request names no album or the
    same one. A bare title + artist also takes the match's spelling ("Megadeath" -> "Megadeth")."""
    if not (meta.get("duration_ms") or meta.get("album")):
        # A bare title + artist (typed, or sent by another app): take the catalogue's spelling.
        old_artist = meta.get("artist")
        for key in ("title", "artist"):
            if found.get(key):
                meta[key] = found[key]
        if meta.get("album_artist") == old_artist:
            meta["album_artist"] = ""
    meta["spotify_track_id"] = found.get("spotify_track_id")
    if not meta.get("isrc"):
        meta["isrc"] = found.get("isrc") or ""
    if meta.get("duration_ms") in (None, 0) and found.get("duration_ms"):
        meta["duration_ms"] = found["duration_ms"]
    if meta.get("album") and not same_album(meta.get("album"), found.get("album")):
        meta["album_artist"] = meta.get("album_artist") or meta.get("artist") or ""
        return
    if not meta.get("album") and found.get("album"):
        meta["album"] = found["album"]
        if found.get("album_artist"):
            meta["album_artist"] = found["album_artist"]    # was only a copy of the track artist
    for key in ("album_artist", "track_no", "disc_no", "year", "cover_url"):
        if not meta.get(key) and found.get(key):
            meta[key] = found[key]
    meta["album_artist"] = meta.get("album_artist") or meta.get("artist") or ""
