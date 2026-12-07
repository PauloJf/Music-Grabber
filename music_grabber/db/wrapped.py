"""The ListenBrainz listen cache behind Wrapped (``music_grabber/wrapped.py``).

``lb_listens`` holds a user's listens, one row each, keyed like ListenBrainz keys them (time + recording msid).
``lb_years`` remembers, per ListenBrainz user and year, whether a full pass over that year finished and when, so
a past year is read once and the current one is topped up instead of fetched again.
"""

import json
from typing import Optional

LISTEN_COLS = ("listened_at", "msid", "artist", "title", "release", "credits", "artist_mbids", "duration_ms", "isrc",
               "recording_mbid", "cover_url")


class WrappedMixin:
    def lb_save_listens(self, user: str, rows: list[dict]) -> int:
        if not rows:
            return 0
        cols = ", ".join(LISTEN_COLS)
        with self._connect() as conn:
            conn.executemany(f"INSERT OR REPLACE INTO lb_listens (lb_user, {cols}) VALUES (?{', ?' * len(LISTEN_COLS)})",
                             [(user, *(r.get(c) for c in LISTEN_COLS)) for r in rows])
            conn.commit()
        return len(rows)

    def lb_listens(self, user: str, start: int, end: int) -> list[dict]:
        """Listens with ``start <= listened_at < end`` (epoch seconds), oldest first."""
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(
                f"SELECT {', '.join(LISTEN_COLS)} FROM lb_listens WHERE lb_user=? AND listened_at>=? AND listened_at<? "
                "ORDER BY listened_at, msid", (user, start, end))]

    def lb_newest(self, user: str, start: int, end: int) -> Optional[int]:
        with self._connect() as conn:
            return conn.execute("SELECT MAX(listened_at) FROM lb_listens WHERE lb_user=? AND listened_at>=? AND listened_at<?",
                                (user, start, end)).fetchone()[0]

    def lb_prune(self, user: str, start: int, end: int, keep: set) -> int:
        """Drop cached listens in the window that a full pass no longer saw (deleted on ListenBrainz)."""
        with self._connect() as conn:
            gone = [(user, r["listened_at"], r["msid"]) for r in conn.execute(
                "SELECT listened_at, msid FROM lb_listens WHERE lb_user=? AND listened_at>=? AND listened_at<?", (user, start, end))
                if (r["listened_at"], r["msid"]) not in keep]
            conn.executemany("DELETE FROM lb_listens WHERE lb_user=? AND listened_at=? AND msid=?", gone)
            conn.commit()
        return len(gone)

    def lb_year(self, user: str, year: int) -> Optional[dict]:
        with self._connect() as conn:
            r = conn.execute("SELECT * FROM lb_years WHERE lb_user=? AND year=?", (user, year)).fetchone()
            return dict(r) if r else None

    def lb_set_year(self, user: str, year: int, **fields) -> None:
        allowed = {"complete", "final", "full_at", "synced_at", "version"}
        fields = {k: v for k, v in fields.items() if k in allowed}
        with self._connect() as conn:
            conn.execute("INSERT OR IGNORE INTO lb_years (lb_user, year) VALUES (?, ?)", (user, year))
            if fields:
                conn.execute(f"UPDATE lb_years SET {', '.join(f'{k}=?' for k in fields)} WHERE lb_user=? AND year=?",
                             (*fields.values(), user, year))
            conn.commit()

    def lb_complete_years(self, user: str) -> list[int]:
        with self._connect() as conn:
            return [r[0] for r in conn.execute("SELECT year FROM lb_years WHERE lb_user=? AND complete=1 ORDER BY year", (user,))]

    def wrapped_grabbed_count(self, start_iso: str, end_iso: str) -> int:
        """Files Music Grabber filed in [start, end) (UTC ISO)."""
        with self._connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM grabbed_files WHERE placed_at>=? AND placed_at<?",
                                (start_iso, end_iso)).fetchone()[0]

    def wrapped_grabbed_keys(self) -> tuple[set, set]:
        """What Music Grabber filed, as (ISRCs, (norm_artist, norm_title) pairs) to recognise it in listens."""
        with self._connect() as conn:
            isrcs = {r[0].upper() for r in conn.execute("SELECT isrc FROM grabbed_files WHERE isrc IS NOT NULL AND isrc<>''")}
            pairs = {(r[0], r[1]) for r in conn.execute(
                "SELECT lt.norm_artist, lt.norm_title FROM grabbed_files gf JOIN library_tracks lt ON lt.path = gf.rel_path "
                "WHERE lt.norm_artist<>'' AND lt.norm_title<>''")}
        return isrcs, pairs

    def lb_extras(self, user: str, year: int) -> Optional[dict]:
        """What a full pass fetched besides listens (fan ranks, similar users), or None."""
        with self._connect() as conn:
            r = conn.execute("SELECT data FROM lb_extras WHERE lb_user=? AND year=?", (user, year)).fetchone()
        return json.loads(r[0]) if r and r[0] else None

    def lb_set_extras(self, user: str, year: int, data: dict, at: str) -> None:
        with self._connect() as conn:
            conn.execute("INSERT INTO lb_extras (lb_user, year, data, fetched_at) VALUES (?,?,?,?) ON CONFLICT(lb_user, year) "
                         "DO UPDATE SET data=excluded.data, fetched_at=excluded.fetched_at", (user, year, json.dumps(data), at))
            conn.commit()

    def lb_artist_rows_before(self, user: str, ts: int) -> list[dict]:
        """The artist columns of every cached listen before ``ts`` (Discoveries: who you had played already)."""
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT artist, credits FROM lb_listens WHERE lb_user=? AND listened_at < ?", (user, int(ts)))]

    def lb_recordings(self, mbids) -> dict:
        """{recording MBID: compact metadata} for the MBIDs already fetched."""
        out: dict = {}
        mbids = list(dict.fromkeys(m for m in mbids if m))
        with self._connect() as conn:
            for i in range(0, len(mbids), 500):
                chunk = mbids[i:i + 500]
                for r in conn.execute(f"SELECT mbid, data FROM lb_recordings WHERE mbid IN ({','.join('?' * len(chunk))})", chunk):
                    out[r[0]] = json.loads(r[1]) if r[1] else {}
        return out

    def lb_save_recordings(self, data: dict, at: str) -> None:
        with self._connect() as conn:
            conn.executemany("INSERT INTO lb_recordings (mbid, data, fetched_at) VALUES (?,?,?) ON CONFLICT(mbid) "
                             "DO UPDATE SET data=excluded.data, fetched_at=excluded.fetched_at",
                             [(k, json.dumps(v), at) for k, v in data.items()])
            conn.commit()

    def mb_languages(self, mbids) -> dict:
        """{release MBID: ISO 639-3 code, or '' when MusicBrainz gave none} for the releases already looked up."""
        out: dict = {}
        mbids = list(dict.fromkeys(m for m in mbids if m))
        with self._connect() as conn:
            for i in range(0, len(mbids), 500):
                chunk = mbids[i:i + 500]
                out.update({r[0]: r[1] for r in conn.execute(
                    f"SELECT mbid, language FROM mb_releases WHERE mbid IN ({','.join('?' * len(chunk))})", chunk)})
        return out

    def mb_save_language(self, mbid: str, language: str, at: str) -> None:
        with self._connect() as conn:
            conn.execute("INSERT INTO mb_releases (mbid, language, fetched_at) VALUES (?,?,?) ON CONFLICT(mbid) "
                         "DO UPDATE SET language=excluded.language, fetched_at=excluded.fetched_at", (mbid, language or "", at))
            conn.commit()

