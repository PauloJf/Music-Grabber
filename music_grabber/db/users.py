"""User accounts and login sessions. Session tokens are stored only as SHA-256 hashes."""

import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Optional


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _user(row) -> dict:
    d = dict(row)
    d.pop("password_hash", None)
    d["prefs"] = json.loads(d.get("prefs") or "{}")
    return d


class UsersMixin:
    def count_users(self) -> int:
        with self._connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]

    def create_user(self, username: str, password_hash: str, role: str) -> dict:
        """Raises ``ValueError('exists')`` for a taken username (case-insensitive)."""
        try:
            with self._connect() as conn:
                cur = conn.execute("INSERT INTO users (username, password_hash, role, prefs, created_at) "
                                   "VALUES (?, ?, ?, '{}', ?)", (username, password_hash, role, _iso(_now())))
                conn.commit()
                uid = cur.lastrowid
        except sqlite3.IntegrityError:
            raise ValueError("exists") from None
        return self.get_user(uid)

    def get_user(self, user_id: int) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        return _user(row) if row else None

    def get_user_credentials(self, username: str) -> Optional[dict]:
        """The user row *with* password_hash, for login only."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        return dict(row) if row else None

    def list_users(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM users ORDER BY username").fetchall()
        return [_user(r) for r in rows]

    def count_admins(self) -> int:
        with self._connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM users WHERE role='admin'").fetchone()[0]

    def password_hash_of(self, user_id: int) -> str:
        """An account's stored password hash, "" when there is no such account."""
        with self._connect() as conn:
            r = conn.execute("SELECT password_hash FROM users WHERE id=?", (user_id,)).fetchone()
            return r[0] if r else ""

    def set_user_password(self, user_id: int, password_hash: str) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE users SET password_hash=? WHERE id=?", (password_hash, user_id))
            conn.commit()

    def set_user_role(self, user_id: int, role: str) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE users SET role=? WHERE id=?", (role, user_id))
            conn.commit()

    def set_user_prefs(self, user_id: int, prefs: dict) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE users SET prefs=? WHERE id=?", (json.dumps(prefs), user_id))
            conn.commit()

    def touch_login(self, user_id: int) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE users SET last_login=? WHERE id=?", (_iso(_now()), user_id))
            conn.commit()

    def delete_user(self, user_id: int) -> bool:
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
            conn.execute("DELETE FROM user_subsonic WHERE user_id=?", (user_id,))
            conn.execute("DELETE FROM artist_taste WHERE user_id=?", (user_id,))
            conn.execute("DELETE FROM artist_plays WHERE user_id=?", (user_id,))
            conn.execute("DELETE FROM song_suggestions WHERE user_id=?", (user_id,))
            conn.execute("DELETE FROM user_avatars WHERE user_id=?", (user_id,))
            conn.execute("DELETE FROM user_totp WHERE user_id=?", (user_id,))
            cur = conn.execute("DELETE FROM users WHERE id=?", (user_id,))
            conn.commit()
            return cur.rowcount > 0

    # ── two-step sign-in (totp.py) ────────────────────────────────────────────
    def get_totp(self, user_id: int) -> Optional[dict]:
        """``{secret, confirmed, last_step, recovery}`` or None. For checking a code only: never return the secret."""
        with self._connect() as conn:
            row = conn.execute("SELECT secret, confirmed, last_step, recovery FROM user_totp WHERE user_id=?", (user_id,)).fetchone()
        return {**dict(row), "recovery": json.loads(row["recovery"])} if row else None

    def totp_users(self) -> set[int]:
        with self._connect() as conn:
            return {r[0] for r in conn.execute("SELECT user_id FROM user_totp WHERE confirmed=1")}

    def start_totp(self, user_id: int, secret: str) -> bool:
        """Keep a secret that waits for its first code. False when a confirmed one is in use."""
        with self._connect() as conn:
            cur = conn.execute("INSERT INTO user_totp (user_id, secret) VALUES (?, ?) ON CONFLICT(user_id) DO UPDATE SET "
                               "secret=excluded.secret, last_step=-1, recovery='[]' WHERE confirmed=0", (user_id, secret))
            conn.commit()
            return cur.rowcount > 0

    def confirm_totp(self, user_id: int, secret: str, step: int, recovery: list[str]) -> bool:
        with self._connect() as conn:
            cur = conn.execute("UPDATE user_totp SET confirmed=1, last_step=?, recovery=? WHERE user_id=? AND secret=? AND confirmed=0",
                               (step, json.dumps(recovery), user_id, secret))
            conn.commit()
            return cur.rowcount > 0

    def use_totp_step(self, user_id: int, secret: str, step: int) -> bool:
        """Mark a code as used. False when it (or a later one) was already: of two sign-ins at once, one wins."""
        with self._connect() as conn:
            cur = conn.execute("UPDATE user_totp SET last_step=? WHERE user_id=? AND secret=? AND last_step<?", (step, user_id, secret, step))
            conn.commit()
            return cur.rowcount > 0

    def use_recovery_code(self, user_id: int, code_hash: str) -> bool:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT recovery FROM user_totp WHERE user_id=? AND confirmed=1", (user_id,)).fetchone()
            left = json.loads(row[0]) if row else []
            found = code_hash in left
            if found:
                left.remove(code_hash)
                conn.execute("UPDATE user_totp SET recovery=? WHERE user_id=?", (json.dumps(left), user_id))
            conn.commit()
            return found

    def set_recovery_codes(self, user_id: int, recovery: list[str]) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE user_totp SET recovery=? WHERE user_id=?", (json.dumps(recovery), user_id))
            conn.commit()

    def delete_totp(self, user_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM user_totp WHERE user_id=?", (user_id,))
            conn.commit()

    # ── profile photos (small data: URLs, kept out of the users rows) ─────────
    def get_avatar(self, user_id: int) -> str:
        with self._connect() as conn:
            r = conn.execute("SELECT data FROM user_avatars WHERE user_id=?", (user_id,)).fetchone()
            return r[0] if r else ""

    def set_avatar(self, user_id: int, data: str) -> None:
        """Save the photo; an empty one removes it."""
        with self._connect() as conn:
            if data:
                conn.execute("INSERT OR REPLACE INTO user_avatars (user_id, data) VALUES (?, ?)", (user_id, data))
            else:
                conn.execute("DELETE FROM user_avatars WHERE user_id=?", (user_id,))
            conn.commit()

    # ── an account's own Navidrome (Subsonic) login ───────────────────────────
    def get_user_subsonic(self, user_id: int) -> Optional[dict]:
        """``{url, username, password}`` or None. The password is for the server calls only: never return it."""
        if not user_id:
            return None
        with self._connect() as conn:
            row = conn.execute("SELECT url, username, password, updated_at FROM user_subsonic WHERE user_id=?",
                               (user_id,)).fetchone()
        return dict(row) if row else None

    def list_user_subsonic(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT user_id, url, username, password FROM user_subsonic ORDER BY user_id").fetchall()
        return [dict(r) for r in rows]

    def set_user_subsonic(self, user_id: int, url: str, username: str, password: str) -> None:
        with self._connect() as conn:
            conn.execute("INSERT INTO user_subsonic (user_id, url, username, password, updated_at) VALUES (?,?,?,?,?) "
                         "ON CONFLICT(user_id) DO UPDATE SET url=excluded.url, username=excluded.username, "
                         "password=excluded.password, updated_at=excluded.updated_at",
                         (user_id, url, username, password, _iso(_now())))
            conn.commit()

    def delete_user_subsonic(self, user_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM user_subsonic WHERE user_id=?", (user_id,))
            conn.execute("DELETE FROM artist_taste WHERE user_id=?", (user_id,))
            conn.commit()
            return cur.rowcount > 0

    # ── sessions ──────────────────────────────────────────────────────────────
    def create_session(self, user_id: int, token: str, ttl_days: int) -> None:
        now = _now()
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE expires_at < ?", (_iso(now),))     # housekeeping
            conn.execute("INSERT INTO sessions (token_hash, user_id, created_at, expires_at, last_seen) "
                         "VALUES (?, ?, ?, ?, ?)",
                         (token_hash(token), user_id, _iso(now), _iso(now + timedelta(days=ttl_days)), _iso(now)))
            conn.commit()

    def session_user(self, token: str, ttl_days: int) -> Optional[dict]:
        """The user a live session token belongs to; slides the expiry forward at most hourly."""
        now = _now()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT u.*, s.last_seen AS _seen FROM sessions s JOIN users u ON u.id = s.user_id "
                "WHERE s.token_hash=? AND s.expires_at > ?", (token_hash(token), _iso(now))).fetchone()
            if not row:
                return None
            if datetime.fromisoformat(row["_seen"]) < now - timedelta(hours=1):
                conn.execute("UPDATE sessions SET last_seen=?, expires_at=? WHERE token_hash=?",
                             (_iso(now), _iso(now + timedelta(days=ttl_days)), token_hash(token)))
                conn.commit()
        d = _user(row)
        d.pop("_seen", None)
        return d

    def delete_session(self, token: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash(token),))
            conn.commit()

    def delete_user_sessions(self, user_id: int, keep_token: Optional[str] = None) -> None:
        with self._connect() as conn:
            if keep_token:
                conn.execute("DELETE FROM sessions WHERE user_id=? AND token_hash<>?", (user_id, token_hash(keep_token)))
            else:
                conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
            conn.commit()
