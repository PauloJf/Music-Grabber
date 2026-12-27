"""Grab queue, candidates, audit events, OAuth tokens, counters."""

from datetime import datetime, timezone
from typing import Optional

from ..matching import two_places
from ..text import normalize_artist, title_key
from .constants import GRAB_NONTERMINAL, GRAB_TERMINAL

# Columns update_grab may set (keyword names become SQL identifiers, so they are checked).
GRAB_COLUMNS = frozenset(
    "playlist_track_id spotify_track_id title artist album album_artist duration_ms isrc track_no "
    "disc_no year cover_url status provider chosen_candidate_id search_override error attempts "
    "progress tmp_path final_path priority created_at updated_at note requested_by source_ref requested_for "
    "dz_track_id genre".split())


class QueueMixin:
    # Audit events kept per queue item. grab_queue rows persist indefinitely, so
    # the per-item log is capped to keep it from growing without bound.
    _EVENTS_PER_ITEM_CAP = 100

    # ── OAuth tokens ──────────────────────────────────────────────────────────
    def get_oauth_token(self, service: str) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM oauth_tokens WHERE service = ?", (service,)
            ).fetchone()
        return dict(row) if row else None

    def save_oauth_token(self, service: str, access_token: str, refresh_token: str,
                         expires_at: str, scope: str) -> None:
        with self._connect() as conn:
            conn.execute("""
                INSERT INTO oauth_tokens (service, access_token, refresh_token, expires_at, scope)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(service) DO UPDATE SET
                    access_token=excluded.access_token,
                    refresh_token=COALESCE(excluded.refresh_token, oauth_tokens.refresh_token),
                    expires_at=excluded.expires_at,
                    scope=excluded.scope
            """, (service, access_token, refresh_token, expires_at, scope))
            conn.commit()

    def delete_oauth_token(self, service: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM oauth_tokens WHERE service = ?", (service,))
            conn.commit()

    # ── Grab queue ────────────────────────────────────────────────────────────
    def has_any_grab(self, spotify_track_id: str) -> bool:
        """Any queue row (terminal or not) exists for this track. Used by the sync
        auto-enqueue so failed/skipped items aren't retried on every cycle."""
        if not spotify_track_id:
            return False
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM grab_queue WHERE spotify_track_id = ? LIMIT 1",
                (spotify_track_id,)).fetchone()
        return row is not None

    def has_nonterminal_grab(self, spotify_track_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT 1 FROM grab_queue WHERE spotify_track_id = ? "
                f"AND status IN ({','.join('?' * len(GRAB_NONTERMINAL))}) LIMIT 1",
                (spotify_track_id, *GRAB_NONTERMINAL),
            ).fetchone()
        return row is not None

    _GRAB_INSERT_COLS = ("playlist_track_id, spotify_track_id, title, artist, album, "
                         "album_artist, duration_ms, isrc, track_no, disc_no, year, "
                         "cover_url, status, priority, created_at, updated_at, requested_by, source_ref, requested_for, "
                         "dz_track_id, genre")
    _GRAB_INSERT_MARKS = ",".join("?" * 21)
    MAX_TEXT = 500                                     # of a title, an artist... (every one is normalised again and again)
    _WHOLE = ("cover_url", "source_ref")

    def find_request(self, requested_by: str, source_ref: str) -> Optional[dict]:
        """The newest queue item an integration filed under this ``source_ref``."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM grab_queue WHERE requested_by=? AND source_ref=? "
                               "ORDER BY id DESC LIMIT 1", (requested_by, source_ref)).fetchone()
        return dict(row) if row else None

    def find_inflight(self, meta: dict) -> Optional[dict]:
        """The non-terminal queue item ``enqueue_grab`` would dedupe ``meta`` against, if any:
        same ``spotify_track_id``, else the same normalized (title, artist)."""
        with self._connect() as conn:
            row = self._inflight(conn, meta)
        return dict(row) if row else None

    def _inflight(self, conn, meta: dict):
        sid = meta.get("spotify_track_id")
        row = sid and conn.execute(f"SELECT * FROM grab_queue WHERE spotify_track_id = ? "
                                   f"AND status IN ({','.join('?' * len(GRAB_NONTERMINAL))}) ORDER BY id LIMIT 1",
                                   (sid, *GRAB_NONTERMINAL)).fetchone()
        return row or self._inflight_by_name(conn, meta)

    @staticmethod
    def _inflight_by_name(conn, meta: dict):
        """The oldest non-terminal item with the same normalized (title, artist), if any. Two songs of one album that
        share a title ("Interlude") are two songs, and so are two Spotify tracks of clearly different lengths (the radio
        edit and the long one)."""
        key = (title_key(meta.get("title")), normalize_artist(meta.get("artist")))
        if key == ("", ""):
            return None
        sid, ms = meta.get("spotify_track_id"), meta.get("duration_ms")

        def another(r) -> bool:
            return two_places(meta, dict(r)) or bool(sid and r["spotify_track_id"] and ms and r["duration_ms"]
                                                     and abs(ms - r["duration_ms"]) > 10_000)
        rows = conn.execute(f"SELECT * FROM grab_queue WHERE status IN ({','.join('?' * len(GRAB_NONTERMINAL))}) ORDER BY id",
                            GRAB_NONTERMINAL)
        return next((r for r in rows if (title_key(r["title"]), normalize_artist(r["artist"])) == key
                     and not another(r)), None)

    def get_grab_items(self, ids: list[int]) -> list[dict]:
        """Several queue items by id, in id order (missing ids are left out)."""
        if not ids:
            return []
        with self._connect() as conn:
            rows = conn.execute(f"SELECT * FROM grab_queue WHERE id IN ({','.join('?' * len(ids))}) ORDER BY id",
                                ids).fetchall()
        return [dict(r) for r in rows]

    def enqueue_grab(self, meta: dict) -> Optional[int]:
        """Insert a pending grab_queue item unless a non-terminal one already exists
        for this track. Returns the new id, or None if skipped.

        Dedupe: the same ``spotify_track_id`` or normalized ``(title, artist)`` in
        the non-terminal queue (``find_inflight``), looked up and inserted in one write
        transaction so concurrent callers can't both pass the check. A re-grab after a
        terminal state (done/failed/skipped) is always allowed."""
        meta = {k: v[:self.MAX_TEXT] if isinstance(v, str) and k not in self._WHOLE else v for k, v in meta.items()}
        sid = meta.get("spotify_track_id")
        now = datetime.now(timezone.utc).isoformat()
        vals = (meta.get("playlist_track_id"), sid, meta.get("title"), meta.get("artist"),
                meta.get("album"), meta.get("album_artist"), meta.get("duration_ms"),
                meta.get("isrc"), meta.get("track_no"), meta.get("disc_no"),
                meta.get("year"), meta.get("cover_url"), "pending",
                meta.get("priority", 0), now, now, meta.get("requested_by"), meta.get("source_ref"),
                meta.get("requested_for"), str(meta.get("dz_track_id") or "") or None, meta.get("genre") or None)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if self._inflight(conn, meta):
                conn.rollback()
                return None
            cur = conn.execute(f"INSERT INTO grab_queue ({self._GRAB_INSERT_COLS}) "
                               f"VALUES ({self._GRAB_INSERT_MARKS})", vals)
            item_id = cur.lastrowid
            self._append_event(conn, item_id, "enqueued", meta.get("title", ""), now)
            conn.commit()
            return item_id

    def _append_event(self, conn, item_id: int, event: str, detail: str, now: str) -> None:
        """Insert one audit event and trim the item's history to the most recent
        ``_EVENTS_PER_ITEM_CAP`` rows. The caller owns the transaction (commits)."""
        conn.execute(
            "INSERT INTO grab_events (queue_item_id, event, detail, created_at) VALUES (?,?,?,?)",
            (item_id, event, detail, now),
        )
        conn.execute(
            "DELETE FROM grab_events WHERE queue_item_id=? AND id NOT IN "
            "(SELECT id FROM grab_events WHERE queue_item_id=? ORDER BY id DESC LIMIT ?)",
            (item_id, item_id, self._EVENTS_PER_ITEM_CAP),
        )

    def transition(self, item_id: int, status: str, detail: str = "", unless: str = "") -> bool:
        """Move a queue item to a new status and append an audit event. An item that is ``unless`` by now is left alone,
        and False returned."""
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            cur = conn.execute("UPDATE grab_queue SET status=?, updated_at=? WHERE id=? AND status<>?",
                               (status, now, item_id, unless))
            if unless and cur.rowcount == 0:
                return False
            self._append_event(conn, item_id, status, detail, now)
        return True

    def add_grab_event(self, item_id: int, event: str, detail: str = "") -> None:
        """Append an audit event to a queue item without changing its status
        (e.g. a non-fatal tag/cover warning during an otherwise-successful grab)."""
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            self._append_event(conn, item_id, event, detail, now)
            conn.commit()

    def prune_grab_events(self) -> int:
        """Enforce the per-item event cap across every item — one-time cleanup for
        databases that accumulated unbounded history before the cap existed.
        Returns the number of rows removed."""
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM grab_events WHERE id NOT IN ("
                "  SELECT id FROM ("
                "    SELECT id, ROW_NUMBER() OVER "
                "      (PARTITION BY queue_item_id ORDER BY id DESC) AS rn"
                "    FROM grab_events) WHERE rn <= ?)",
                (self._EVENTS_PER_ITEM_CAP,),
            )
            conn.commit()
            return cur.rowcount

    def bump_grabbed_total(self, n: int = 1) -> None:
        """Increment the all-time 'tracks grabbed' counter. Persistent and
        independent of the queue rows, so it survives Clear completed / Delete."""
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO app_counters (key, value) VALUES ('grabbed_total', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = value + excluded.value",
                (n,))
            conn.commit()

    def get_grabbed_total(self) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM app_counters WHERE key='grabbed_total'").fetchone()
        return int(row["value"]) if row else 0

    def set_last_sync(self, epoch: float) -> None:
        """Persist when a Spotify sync last finished, so a CLI process (which has no sync
        thread of its own) can report it. Whole seconds."""
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO app_counters (key, value) VALUES ('last_sync_epoch', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (int(epoch),))
            conn.commit()

    def get_last_sync(self) -> float:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM app_counters WHERE key='last_sync_epoch'").fetchone()
        return float(row["value"]) if row else 0.0

    def get_queue_counts(self) -> dict:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS n FROM grab_queue GROUP BY status"
            ).fetchall()
        return {r["status"]: r["n"] for r in rows}

    def claim_next_grab(self) -> Optional[dict]:
        """Atomically move the highest-priority pending item to 'searching' and
        return it. CAS on status so concurrent workers can't claim the same row."""
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM grab_queue WHERE status='pending' "
                "ORDER BY priority DESC, id ASC LIMIT 1"
            ).fetchone()
            if not row:
                return None
            cur = conn.execute(
                "UPDATE grab_queue SET status='searching', updated_at=? WHERE id=? AND status='pending'",
                (now, row["id"]),
            )
            conn.commit()
            if cur.rowcount != 1:
                return None
            item = dict(row)
            item["status"] = "searching"
            return item

    def update_grab(self, item_id: int, **fields) -> None:
        if not fields:
            return
        fields.pop("updated_at", None)
        cols, now = self._set_clause(fields), datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(f"UPDATE grab_queue SET {cols} WHERE id=?", (*fields.values(), now, item_id))

    @staticmethod
    def _set_clause(fields: dict) -> str:
        """``a=?, b=?, updated_at=?`` for an UPDATE, refusing anything that is not a queue column."""
        bad = set(fields) - GRAB_COLUMNS
        if bad:
            raise ValueError(f"unknown grab_queue column(s): {', '.join(sorted(bad))}")
        return ", ".join(f"{k}=?" for k in (*fields, "updated_at"))

    def delete_grab(self, item_id: int) -> bool:
        """Remove a queue item and its candidates/events. Deletes the children
        explicitly (not just via ON DELETE CASCADE) so it's correct on older
        databases created before FK enforcement. Returns True if a row was
        removed. Note: this only drops the queue bookkeeping — a file already
        downloaded and filed into the library is untouched."""
        with self._connect() as conn:
            conn.execute("DELETE FROM grab_candidates WHERE queue_item_id=?", (item_id,))
            conn.execute("DELETE FROM grab_events WHERE queue_item_id=?", (item_id,))
            cur = conn.execute("DELETE FROM grab_queue WHERE id=?", (item_id,))
            conn.commit()
            return cur.rowcount > 0

    def delete_completed_grabs(self) -> int:
        """Remove every completed ('done') queue item and its children — the
        History "Clear completed" action. Downloaded files already filed into the
        library are untouched; this only clears the queue bookkeeping. Returns the
        number of items removed."""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")                  # subqueries, not an id list: SQLite caps how many ids fit
            done = "(SELECT id FROM grab_queue WHERE status='done')"
            conn.execute(f"DELETE FROM grab_candidates WHERE queue_item_id IN {done}")
            conn.execute(f"DELETE FROM grab_events WHERE queue_item_id IN {done}")
            cur = conn.execute("DELETE FROM grab_queue WHERE status='done'")
            conn.commit()
            return cur.rowcount

    def get_grab_item(self, item_id: int) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM grab_queue WHERE id=?", (item_id,)).fetchone()
        return dict(row) if row else None

    def get_queue(self, status: str = "") -> list[dict]:
        """The queue, by status; "unfinished" is everything but the finished and skipped items (which pile up)."""
        with self._connect() as conn:
            if status == "unfinished":
                rows = conn.execute("SELECT * FROM grab_queue WHERE status NOT IN ('done', 'skipped') "
                                    "ORDER BY priority DESC, id DESC").fetchall()
            elif status:
                rows = conn.execute(
                    "SELECT * FROM grab_queue WHERE status=? ORDER BY priority DESC, id DESC",
                    (status,)).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM grab_queue ORDER BY priority DESC, id DESC").fetchall()
        return [dict(r) for r in rows]

    def get_queue_states(self) -> list[dict]:
        """Just what tells whether a track is queued already, for every item, in ``get_queue``'s order."""
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT id, title, artist, album, track_no, disc_no, duration_ms, dz_track_id, final_path, status, progress, error "
                "FROM grab_queue ORDER BY priority DESC, id DESC")]

    def requeue_grabs(self, status: str, detail: str, **fields) -> int:
        """Put every item in ``status`` back in line, setting ``fields`` on each, in one transaction. Returns how many."""
        sets = self._set_clause({"status": "pending", **fields})
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")                  # nobody moves an item between the look and the update
            ids = [r[0] for r in conn.execute("SELECT id FROM grab_queue WHERE status=?", (status,))]
            conn.execute(f"UPDATE grab_queue SET {sets} WHERE status=?", ("pending", *fields.values(), now, status))
            for i in ids:
                self._append_event(conn, i, "pending", detail, now)
        return len(ids)

    def top_priority(self) -> int:
        with self._connect() as conn:
            return conn.execute("SELECT COALESCE(MAX(priority), 0) FROM grab_queue WHERE status='pending'").fetchone()[0]

    def cancel_pending(self) -> int:
        """Skip every item that has not started, in one transaction. Returns how many."""
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            ids = [r[0] for r in conn.execute("SELECT id FROM grab_queue WHERE status='pending'")]
            conn.execute("UPDATE grab_queue SET status='skipped', updated_at=? WHERE status='pending'", (now,))
            for i in ids:
                self._append_event(conn, i, "skipped", "cancelled (all waiting)", now)
        return len(ids)

    def get_items_awaiting_analysis(self, since_iso: str) -> list[dict]:
        """Finished items filed for a BPM Tagger to analyse (they have an ``analysis`` event) that
        have no ``analysis_result`` event yet, updated since `since_iso`. Oldest first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT q.* FROM grab_queue q WHERE q.status='done' AND q.updated_at >= ? "
                "AND EXISTS (SELECT 1 FROM grab_events e WHERE e.queue_item_id=q.id AND e.event='analysis') "
                "AND NOT EXISTS (SELECT 1 FROM grab_events e WHERE e.queue_item_id=q.id AND e.event='analysis_result') "
                "ORDER BY q.id", (since_iso,)).fetchall()
        return [dict(r) for r in rows]

    def get_last_change(self) -> str:
        """Cheap token that changes whenever grabber state does — lets the client
        gate cache invalidation instead of blindly refetching lists."""
        with self._connect() as conn:
            q = conn.execute("SELECT MAX(updated_at) FROM grab_queue").fetchone()[0] or ""
            p = conn.execute("SELECT MAX(last_synced_at) FROM playlists").fetchone()[0] or ""
            n = conn.execute("SELECT COUNT(*) FROM grab_queue").fetchone()[0]
        return f"{q}|{p}|{n}"

    def get_active_grabs(self) -> list[dict]:
        """Non-terminal queue items (for the live status poll)."""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT id, status, progress, title, artist FROM grab_queue "
                f"WHERE status IN ({','.join('?' * len(GRAB_NONTERMINAL))}) "
                f"ORDER BY priority DESC, id ASC", GRAB_NONTERMINAL).fetchall()
        return [dict(r) for r in rows]

    def get_grab_history(self, limit: int = 100) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM grab_queue WHERE status IN "
                f"({','.join('?' * len(GRAB_TERMINAL))}) ORDER BY updated_at DESC LIMIT ?",
                (*GRAB_TERMINAL, limit)).fetchall()
        return [dict(r) for r in rows]

    def add_grab_candidates(self, item_id: int, candidates: list[dict]) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM grab_candidates WHERE queue_item_id=?", (item_id,))
            conn.executemany("""
                INSERT INTO grab_candidates
                    (queue_item_id, provider, provider_track_id, title, artist, album,
                     duration_ms, isrc, quality, score, score_breakdown, url, cover_url, rank)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, [(item_id, c.get("provider"), c.get("provider_track_id"), c.get("title"),
                   c.get("artist"), c.get("album"), c.get("duration_ms"), c.get("isrc"),
                   c.get("quality"), c.get("score"), c.get("score_breakdown"),
                   c.get("url"), c.get("cover_url"), c.get("rank")) for c in candidates])
            conn.commit()

    def get_grab_candidates(self, item_id: int) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM grab_candidates WHERE queue_item_id=? ORDER BY rank",
                (item_id,)).fetchall()
        return [dict(r) for r in rows]

    def get_grab_candidates_of(self, item_ids: list) -> dict:
        """{item id: its candidates by rank} for several items at once."""
        out: dict = {}
        with self._connect() as conn:
            for i in range(0, len(item_ids), 500):
                chunk = item_ids[i:i + 500]
                for r in conn.execute("SELECT * FROM grab_candidates WHERE queue_item_id IN "
                                      f"({','.join('?' * len(chunk))}) ORDER BY rank", chunk):
                    out.setdefault(r["queue_item_id"], []).append(dict(r))
        return out

    def get_grab_candidate(self, candidate_id: int) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM grab_candidates WHERE id=?",
                               (candidate_id,)).fetchone()
        return dict(row) if row else None

    def get_grab_events(self, item_id: int) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM grab_events WHERE queue_item_id=? ORDER BY id", (item_id,)).fetchall()
        return [dict(r) for r in rows]

    def reset_inflight_grabs(self) -> int:
        """Startup recovery: return in-flight (non-terminal, non-awaiting) items to
        'pending'. Leaves awaiting_user (needs the human) alone."""
        inflight = ("searching", "downloading", "transcoding", "tagging", "placing")
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                f"UPDATE grab_queue SET status='pending', progress=0, updated_at=? "
                f"WHERE status IN ({','.join('?' * len(inflight))})",
                (now, *inflight))
            conn.commit()
            return cur.rowcount
