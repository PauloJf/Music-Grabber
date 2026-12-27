"""Library-index cache: what the library already has, as loaded by a LibrarySource."""

from typing import Iterable, Optional

from ..library_browse import View, fold


class LibraryMixin:
    _LT_COLS = ("path", "change_token", "source", "title", "artist", "album", "album_artist",
                "duration_ms", "isrc", "track_no", "disc_no", "year", "norm_title", "norm_artist",
                "spotify_track_id")

    def library_tokens(self, source: str) -> dict:
        """{path: change_token} for rows this source loaded."""
        with self._connect() as conn:
            return {r["path"]: r["change_token"] for r in conn.execute(
                "SELECT path, change_token FROM library_tracks WHERE source = ?", (source,))}

    def library_upsert(self, rows: Iterable[dict]) -> int:
        vals = [tuple(r.get(c) for c in self._LT_COLS) for r in rows]
        if not vals:
            return 0
        cols = ", ".join(self._LT_COLS)
        updates = ", ".join(f"{c}=excluded.{c}" for c in self._LT_COLS if c != "path")
        with self._connect() as conn:
            conn.executemany(
                f"INSERT INTO library_tracks ({cols}) VALUES ({','.join('?' * len(self._LT_COLS))}) "
                f"ON CONFLICT(path) DO UPDATE SET {updates}", vals)
            self._bump_library(conn)
            conn.commit()
        return len(vals)

    def library_delete(self, paths: Iterable[str]) -> int:
        paths = list(paths)
        n = 0
        with self._connect() as conn:
            for i in range(0, len(paths), 500):
                chunk = paths[i:i + 500]
                cur = conn.execute(
                    f"DELETE FROM library_tracks WHERE path IN ({','.join('?' * len(chunk))})", chunk)
                n += cur.rowcount
            if n: self._bump_library(conn)
            conn.commit()
        return n

    def library_delete_other_sources(self, source: str) -> int:
        """Drop the rows another source loaded."""
        with self._connect() as conn:
            n = conn.execute("DELETE FROM library_tracks WHERE source <> ?", (source,)).rowcount
            if n: self._bump_library(conn)
            conn.commit()
        return n

    # Every write to library_tracks bumps this counter in the same transaction, so a cached view knows when it is
    # stale, also when another process (the CLI) did the writing.
    def _bump_library(self, conn) -> None:
        conn.execute("INSERT INTO app_counters (key, value) VALUES ('library_revision', 1) "
                     "ON CONFLICT(key) DO UPDATE SET value = value + 1")

    def library_view(self) -> View:
        """The whole library grouped for browsing, rebuilt only after it changed. Shared: never modify its rows."""
        with self._view_lock:                        # one build at a time, the others wait for it
            with self._connect() as conn:
                conn.execute("BEGIN")                # the revision and the rows from one snapshot
                r = conn.execute("SELECT value FROM app_counters WHERE key='library_revision'").fetchone()
                rev = r[0] if r else 0
                if self._view is None or self._view[0] != rev:
                    self._view = (rev, View([dict(x) for x in conn.execute(
                        "SELECT path, title, artist, album, album_artist, track_no, disc_no, year, duration_ms, isrc "
                        "FROM library_tracks")]))
            return self._view[1]

    def library_random(self, n: int) -> list[dict]:
        """Up to ``n`` cached tracks in random order (Shuffle all)."""
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT path, title, artist, album, album_artist, track_no, disc_no, year, duration_ms FROM library_tracks "
                "ORDER BY RANDOM() LIMIT ?", (int(n),))]

    def library_track(self, path: str):
        """One cached library row by its path, or None."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM library_tracks WHERE path = ?", (path,)).fetchone()
        return dict(row) if row else None

    def library_count(self) -> int:
        with self._connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM library_tracks").fetchone()[0]

    def library_list(self, query: str = "", limit: int = 100, offset: int = 0) -> tuple[list[dict], int]:
        """A page of the cached library ordered artist, album, disc, track, title, and the total
        that matched. `query`: every word must appear in the title, artist, album, album artist or
        path, ignoring case and accents ("nao" finds "Não"); no wildcards."""
        words = [fold(w) for w in (query or "").split() if w.strip()]
        rows = self.library_view().listing
        if words:
            rows = [x for x in rows if all(w in x[0] for w in words)]
        offset = max(0, int(offset))
        return [{k: r[k] for k in self._LIST_COLS} for _, r in rows[offset:offset + int(limit)]], len(rows)

    _LIST_COLS = ("path", "title", "artist", "album", "album_artist", "duration_ms", "year", "track_no", "disc_no")

    def library_has_path(self, path: str) -> bool:
        with self._connect() as conn:
            return conn.execute("SELECT 1 FROM library_tracks WHERE path = ? LIMIT 1",
                                (path,)).fetchone() is not None

    def library_find_by_spotify_id(self, spotify_track_id: str) -> list[dict]:
        if not spotify_track_id:
            return []
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM library_tracks WHERE spotify_track_id = ? ORDER BY path", (spotify_track_id,))]

    def library_tags(self, paths: list) -> dict:
        """{path: {isrc, norm_artist, norm_title, duration_ms}} for the paths the cache knows."""
        out: dict = {}
        paths = list(dict.fromkeys(paths))
        with self._connect() as conn:
            for i in range(0, len(paths), 500):
                chunk = paths[i:i + 500]
                for r in conn.execute(
                        "SELECT path, isrc, norm_artist, norm_title, duration_ms FROM library_tracks "
                        f"WHERE path IN ({','.join('?' * len(chunk))})", chunk):
                    out[r["path"]] = dict(r)
        return out

    def library_tagged(self) -> list[dict]:
        """Library files that carry a Spotify id tag."""
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT path, spotify_track_id, isrc, change_token FROM library_tracks "
                "WHERE spotify_track_id IS NOT NULL AND spotify_track_id != '' ORDER BY path")]

    def library_find_by_isrc(self, isrc: str) -> list[dict]:
        if not isrc:
            return []
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM library_tracks WHERE isrc = ? COLLATE NOCASE",
                                (isrc,)).fetchall()
        return [dict(r) for r in rows]

    def library_find_candidates(self, norm_artist: Optional[str], norm_title: Optional[str]) -> list[dict]:
        """Cheap SQL prefilter: rows sharing the normalized artist OR title.
        The fuzzy scorer in matching.py makes the final decision."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM library_tracks WHERE norm_artist = ? OR norm_title = ?",
                (norm_artist or "", norm_title or "")).fetchall()
        return [dict(r) for r in rows]
