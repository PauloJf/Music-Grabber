"""Getting what is keyed by Deezer ids across Deezer's shutdown.

Follows, hides, dismissals and the artist map are stored under Deezer ids, which mean nothing once Deezer's catalogue
is closed. Two steps, both from the background thread, a few artists at a time (MusicBrainz takes one call a second):

* ``save``: while Deezer still answers, write the MusicBrainz id beside each artist's Deezer id and the ISRC beside
  each song's (``catalog_ids``). Nothing that works today changes.
* ``move``: once the open catalogue has taken over for good, put every artist under its MusicBrainz id, with the
  follows, hides, dismissals and announced releases that belong to it. An artist nobody can name with certainty stays
  as it is and is tried again later.
"""

import logging
from datetime import datetime, timedelta, timezone

from . import deezer_catalog as dc
from .catalog import Catalog
from .deezer_catalog import CatalogError

log = logging.getLogger(__name__)

SAVE_BATCH, MOVE_BATCH, SONG_BATCH = 20, 30, 40
RETRY_DAYS = 30
FAILURES_BEFORE_GIVING_UP = 3


class IdBridge:
    def __init__(self, db, catalog: Catalog):
        self.db, self.cat = db, catalog

    def step(self) -> bool:
        """One small batch. True when there is more to do."""
        try:
            return self.move() if self.cat.open_now() else self.save()
        except Exception:                                      # must never take the background thread down
            log.exception("moving Deezer ids failed")
            return False

    def _artists(self, limit: int) -> list[dict]:
        retry = (datetime.now(timezone.utc) - timedelta(days=RETRY_DAYS)).isoformat()
        return self.db.deezer_artists_without_mbid(retry, limit)

    def _look_up(self, a: dict) -> str:
        mbid, _, _ = self.cat.open.match_artist(a["name"], self.db.isrcs_of_artist(a["norm"]) if a["norm"] else [], a["id"])
        self.db.save_catalog_id("artist", a["id"], mbid=mbid or "", name=a["name"])
        return mbid or ""

    def save(self) -> bool:
        if not dc.health.down:
            for ref in self.db.deezer_songs_unsaved(SONG_BATCH):
                try:
                    t = dc.track_page(ref)
                except CatalogError:
                    break
                self.db.save_catalog_id("track", ref, isrc=t.get("isrc") or "", name=t.get("title") or "",
                                        artist=t.get("artist") or "")
        todo, failures = self._artists(SAVE_BATCH + 1), 0
        for a in todo[:SAVE_BATCH]:
            try:
                self._look_up(a)
            except CatalogError as exc:
                failures += 1
                log.debug("MusicBrainz id for %s not read: %s", a["id"], exc)
                if failures >= FAILURES_BEFORE_GIVING_UP:
                    break
        return len(todo) > SAVE_BATCH or failures > 0

    def move(self) -> bool:
        failures = 0
        todo = self._artists(MOVE_BATCH)                       # first the ones whose MusicBrainz id is not known yet
        for a in todo:
            try:
                self._look_up(a)
            except CatalogError as exc:
                failures += 1
                log.debug("MusicBrainz id for %s not read: %s", a["id"], exc)
                if failures >= FAILURES_BEFORE_GIVING_UP:
                    return True
        ready = self.db.deezer_artists_to_move(MOVE_BATCH)
        for a in ready:
            try:
                albums = self.cat.artist_albums(a["mbid"]) if a["listed"] else []
            except CatalogError as exc:
                failures += 1
                log.debug("releases of %s not read: %s", a["mbid"], exc)
                if failures >= FAILURES_BEFORE_GIVING_UP:
                    return True
                continue
            self.db.move_artist(a["id"], a["mbid"], a["name"], albums)
            if albums:
                self.db.save_albums(a["mbid"], a["name"], albums)      # covers at once; the pass reads the new releases
        return bool(todo or ready)
