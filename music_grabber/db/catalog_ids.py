"""What each Deezer id is called elsewhere (``catalog_ids``), and moving an artist from one id to the other."""

from datetime import datetime, timezone
from typing import Optional

from ..text import normalize_title

NUMERIC = "NOT GLOB '*[^0-9]*'"
# Every place that keeps an artist by Deezer id for good (the caches are read again under the new id).
_ARTISTS = f"""
    SELECT dz_artist_id AS id, name, norm_name AS norm, active * 2 + 1 AS listed FROM artist_map
        WHERE dz_artist_id <> '' AND dz_artist_id {NUMERIC}
    UNION ALL SELECT dz_artist_id, name, '', follow FROM artist_prefs WHERE dz_artist_id {NUMERIC}
    UNION ALL SELECT d.ref, COALESCE(r.rel_name, s.name), '', 0 FROM item_dismissals d
        LEFT JOIN related_cache r ON r.rel_id = d.ref LEFT JOIN catalog_ids s ON s.kind = 'artist' AND s.dz_id = d.ref
        WHERE d.kind = 'artist' AND d.ref {NUMERIC}"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class CatalogIdsMixin:
    def counter(self, key: str) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM app_counters WHERE key=?", (key,)).fetchone()
        return int(row[0]) if row else 0

    def set_counter(self, key: str, value: int) -> None:
        with self._connect() as conn:
            if value:
                conn.execute("INSERT INTO app_counters (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET "
                             "value=excluded.value", (key, int(value)))
            else:
                conn.execute("DELETE FROM app_counters WHERE key=?", (key,))
            conn.commit()

    def catalog_id(self, kind: str, dz_id: str) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM catalog_ids WHERE kind=? AND dz_id=?", (kind, str(dz_id))).fetchone()
        return dict(row) if row else None

    def save_catalog_id(self, kind: str, dz_id: str, *, mbid: str = "", isrc: str = "", name: str = "", artist: str = "") -> None:
        with self._connect() as conn:
            conn.execute("INSERT INTO catalog_ids (kind, dz_id, mbid, isrc, name, artist, checked_at) VALUES (?,?,?,?,?,?,?) "
                         "ON CONFLICT(kind, dz_id) DO UPDATE SET mbid=excluded.mbid, isrc=excluded.isrc, name=excluded.name, "
                         "artist=excluded.artist, checked_at=excluded.checked_at",
                         (kind, str(dz_id), mbid, isrc, name, artist, _now()))
            if isrc:                                       # a queued song known only by its Deezer id
                conn.execute("UPDATE grab_queue SET isrc=? WHERE dz_track_id=? AND (isrc IS NULL OR isrc='')", (isrc, str(dz_id)))
            conn.commit()

    def artist_name_of(self, dz_id: str) -> str:
        with self._connect() as conn:
            for table, col, name in (("artist_map", "dz_artist_id", "name"), ("artist_prefs", "dz_artist_id", "name"),
                                     ("release_cache", "dz_artist_id", "artist_name"), ("related_cache", "rel_id", "rel_name")):
                row = conn.execute(f"SELECT {name} FROM {table} WHERE {col}=? AND {name} <> '' LIMIT 1", (dz_id,)).fetchone()
                if row:
                    return row[0]
        return ""

    def album_known(self, dz_id: str) -> Optional[dict]:
        """{title, artist_name} of an album seen before, from the caches."""
        with self._connect() as conn:
            for table in ("album_cache", "release_cache"):
                row = conn.execute(f"SELECT title, artist_name FROM {table} WHERE dz_album_id=? LIMIT 1", (dz_id,)).fetchone()
                if row and row["title"] and row["artist_name"]:
                    return dict(row)
        return None

    def isrcs_of_artist(self, norm: str, limit: int = 3) -> list[str]:
        with self._connect() as conn:
            return [r[0] for r in conn.execute("SELECT isrc FROM library_tracks WHERE norm_artist=? AND isrc IS NOT NULL "
                                               "AND isrc <> '' LIMIT ?", (norm, limit))]

    def deezer_artists_without_mbid(self, retry_before: str, limit: int) -> list[dict]:
        """[{id, name, norm}] kept under a Deezer id with no MusicBrainz id beside it, your own artists first. One that
        was looked for in vain comes back once its last look is older than ``retry_before``."""
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(
                f"SELECT a.id, MAX(a.name) AS name, MAX(a.norm) AS norm FROM ({_ARTISTS}) a "
                "LEFT JOIN catalog_ids c ON c.kind='artist' AND c.dz_id = a.id "
                "WHERE a.name <> '' AND (c.dz_id IS NULL OR (c.mbid = '' AND c.checked_at < ?)) "
                "GROUP BY a.id ORDER BY MAX(a.listed) DESC, a.id LIMIT ?", (retry_before, limit))]

    def deezer_artists_to_move(self, limit: int) -> list[dict]:
        """[{id, name, mbid, listed}] still under a Deezer id though the MusicBrainz id is known. ``listed``: its
        releases are kept (it is in the artist map, or someone follows it)."""
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(
                f"SELECT a.id, MAX(a.name) AS name, c.mbid, MAX(a.listed) AS listed FROM ({_ARTISTS}) a "
                "JOIN catalog_ids c ON c.kind='artist' AND c.dz_id = a.id AND c.mbid <> '' "
                "GROUP BY a.id ORDER BY MAX(a.listed) DESC, a.id LIMIT ?", (limit,))]

    def deezer_songs_unsaved(self, limit: int) -> list[str]:
        """Deezer track ids that will need a name of their own: queued without an ISRC, or dismissed suggestions."""
        with self._connect() as conn:
            return [r[0] for r in conn.execute(
                f"SELECT id FROM (SELECT dz_track_id AS id FROM grab_queue WHERE dz_track_id <> '' AND dz_track_id {NUMERIC} "
                "AND (isrc IS NULL OR isrc='') AND status <> 'done' "
                f"UNION SELECT ref FROM item_dismissals WHERE kind='song' AND ref {NUMERIC}) "
                "WHERE id NOT IN (SELECT dz_id FROM catalog_ids WHERE kind='track') LIMIT ?", (limit,))]

    def dismissed_songs(self, user_id: int) -> list[dict]:
        """[{title, artist}] of the songs this user dismissed, as far as they were saved: the same song has another id
        in another catalogue."""
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT c.name AS title, c.artist FROM item_dismissals d JOIN catalog_ids c ON c.kind='track' AND c.dz_id=d.ref "
                "WHERE d.user_id=? AND d.kind='song' AND c.name <> ''", (user_id,))]

    def move_artist(self, old: str, new: str, name: str, albums: list[dict]) -> None:
        """Put everything kept under the id ``old`` under ``new``, in one go. ``albums`` are the new catalogue's: what
        was dismissed carries over to the release with the same title, and all of them count as announced (the
        back catalogue under new ids is not news)."""
        with self._connect() as conn:
            was: dict[str, list] = {}
            for table in ("release_cache", "album_cache"):
                for r in conn.execute(f"SELECT dz_album_id AS id, title, kind FROM {table} WHERE dz_artist_id=?", (old,)):
                    was.setdefault(normalize_title(r["title"]), []).append((r["id"], r["kind"]))
            for a in albums:
                same = was.get(normalize_title(a["title"]), [])
                exact = [i for i, kind in same if kind == a["kind"]]      # a single and its album often share a title
                for i in set(exact or [i for i, _ in same]):
                    conn.execute("INSERT OR IGNORE INTO item_dismissals (user_id, kind, ref) SELECT user_id, kind, ? "
                                 "FROM item_dismissals WHERE ref=? AND kind IN ('release','album')", (a["dz_id"], i))
                conn.execute("INSERT OR IGNORE INTO release_notified (dz_album_id, notified_at) VALUES (?,?)", (a["dz_id"], _now()))
            conn.execute("UPDATE artist_map SET dz_artist_id=? WHERE dz_artist_id=?", (new, old))
            conn.execute("INSERT INTO artist_prefs (user_id, dz_artist_id, name, follow, hide_releases, hide_suggestions) "
                         "SELECT user_id, ?, name, follow, hide_releases, hide_suggestions FROM artist_prefs WHERE dz_artist_id=? "
                         "ON CONFLICT(user_id, dz_artist_id) DO UPDATE SET follow=MAX(follow, excluded.follow), "
                         "hide_releases=MAX(hide_releases, excluded.hide_releases), "
                         "hide_suggestions=MAX(hide_suggestions, excluded.hide_suggestions)", (new, old))
            conn.execute("INSERT OR IGNORE INTO item_dismissals (user_id, kind, ref) SELECT user_id, kind, ? FROM item_dismissals "
                         "WHERE ref=? AND kind='artist'", (new, old))
            conn.execute("DELETE FROM item_dismissals WHERE ref=? AND kind='artist'", (old,))
            for table in ("artist_prefs", "release_cache", "album_cache", "artist_checks", "related_cache", "related_checks"):
                conn.execute(f"DELETE FROM {table} WHERE dz_artist_id=?", (old,))
            conn.commit()
