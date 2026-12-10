"""Pending "add this song to that BPM Tagger account" claims (tagger_link.py)."""

from datetime import datetime, timedelta, timezone
from typing import Optional

from ..text import normalize_artist, normalize_title


def _now() -> datetime:
    return datetime.now(timezone.utc)


def song_key(meta: dict) -> str:
    """ISRC when known, else the normalised artist + title: one claim per song and account."""
    isrc = str(meta.get("isrc") or "").strip().upper()
    if isrc:
        return f"isrc:{isrc}"
    return f"t:{normalize_artist(meta.get('artist') or '')}|{normalize_title(meta.get('title') or '')}"


class ClaimsMixin:
    def add_tagger_claim(self, owner: str, meta: dict) -> bool:
        """Queue a claim (a no-op for one already queued; a finished or expired one is
        re-armed, since the account asked again). True when it is new or re-armed."""
        title, artist = str(meta.get("title") or "").strip(), str(meta.get("artist") or "").strip()
        isrc = str(meta.get("isrc") or "").strip().upper()
        if not owner or not (isrc or (title and artist)):
            return False
        now = _now().isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO tagger_claims (owner, song_key, title, artist, isrc, state, next_at, created_at, updated_at) "
                "VALUES (?,?,?,?,?, 'pending', ?, ?, ?) ON CONFLICT(owner, song_key) DO UPDATE SET "
                "state='pending', attempts=0, next_at=excluded.next_at, created_at=excluded.created_at, "
                "updated_at=excluded.updated_at, title=excluded.title, artist=excluded.artist "
                "WHERE tagger_claims.state != 'pending'",
                (owner, song_key(meta), title, artist, isrc, now, now, now))
            conn.commit()
            return cur.rowcount > 0

    def due_tagger_claims(self, limit: int = 500, now: Optional[datetime] = None) -> list[dict]:
        at = (now or _now()).isoformat()
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM tagger_claims WHERE state='pending' AND (next_at IS NULL OR next_at <= ?) "
                                "ORDER BY owner, id LIMIT ?", (at, limit)).fetchall()
        return [dict(r) for r in rows]

    def settle_tagger_claim(self, claim_id: int, state: str, result: str) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE tagger_claims SET state=?, result=?, updated_at=? WHERE id=?",
                         (state, result, _now().isoformat(), claim_id))
            conn.commit()

    def retry_tagger_claim(self, claim_id: int, attempts: int, delay: timedelta, result: str = "") -> None:
        now = _now()
        with self._connect() as conn:
            conn.execute("UPDATE tagger_claims SET attempts=?, next_at=?, result=?, updated_at=? WHERE id=?",
                         (attempts, (now + delay).isoformat(), result, now.isoformat(), claim_id))
            conn.commit()

    def tagger_claim_counts(self) -> dict:
        with self._connect() as conn:
            rows = conn.execute("SELECT state, COUNT(*) FROM tagger_claims GROUP BY state").fetchall()
        return {r[0]: r[1] for r in rows}
