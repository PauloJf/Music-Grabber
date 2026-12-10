"""Link Music Grabber accounts to BPM Tagger accounts, so what an account queues joins its library there.

BPM Tagger keeps one shared pool of music plus a library per account. A song Music Grabber files lands in
the pool with no owner; this module tells BPM Tagger whose it is, over HTTP only (never a shared database):

* **Which account.** ``owner_for(user_id)``: the BPM Tagger account the admin picked on the Users page
  (``prefs["tagger_account"]``), else the one the account's own library login proves, when that login points at
  BPM Tagger's Subsonic API (same server as ``BPM_TAGGER_URL``: the Subsonic user name *is* the account name).
* **Claims.** Queuing a track (Browse, Discover, a release) as a linked account records a claim
  ``(owner, song)``. Claims don't wait for this download: one for a song the library already has, or one that
  another account queued first, resolves the same way.
* **Sending.** ``ClaimSender`` posts due claims to ``POST /api/v1/library-items`` (an API key with the
  ``ingest`` scope, ``BPM_TAGGER_API_KEY``). BPM Tagger finds the song by ISRC or exact title + artist, which
  are the tags Music Grabber wrote. ``not_found`` (not filed or not scanned yet) is retried with a growing
  delay for up to ``CLAIM_MAX_DAYS``; ``added``, ``whole_pool`` and ``removed_by_owner`` are final.

Inert until ``BPM_TAGGER_URL`` and ``BPM_TAGGER_API_KEY`` are both set.
"""

import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import urlsplit

import requests

log = logging.getLogger(__name__)

TIMEOUT = 15
CLAIM_BATCH = 200                    # BPM Tagger takes up to 500 per call
CLAIM_MAX_DAYS = 30
FINAL = ("added", "whole_pool", "removed_by_owner")
FIRST_WAIT = 60                      # seconds after start before the first pass (let the index load)
IDLE_SECONDS = 120


class TaggerLinkError(Exception):
    def __init__(self, code: str, message: str = "", http: int = 502):
        super().__init__(message or code)
        self.code, self.http = code, http


def configured(config: dict) -> bool:
    return bool((config.get("bpm_tagger_url") or "").strip() and config.get("bpm_tagger_api_key"))


def same_server(a: str, b: str) -> bool:
    """Two base URLs name the same server: host, port and path compared, scheme and case ignored."""
    def key(u: str):
        p = urlsplit((u or "").strip())
        if not p.netloc:
            return None
        port = p.port or (443 if p.scheme == "https" else 80)
        return (p.hostname or "").lower(), port, p.path.rstrip("/")
    ka = key(a)
    return ka is not None and ka == key(b)


def retry_delay(attempts: int) -> timedelta:
    """2, 4, 8 ... minutes, then every 6 hours."""
    return timedelta(minutes=min(2 ** max(1, attempts), 360))


class TaggerClient:
    def __init__(self, config: dict, session=None):
        self.base = (config.get("bpm_tagger_url") or "").strip().rstrip("/")
        self.key = config.get("bpm_tagger_api_key") or ""
        if not (self.base and self.key):
            raise TaggerLinkError("not_configured", "set BPM_TAGGER_URL and BPM_TAGGER_API_KEY", 409)
        self.http = session or requests.Session()

    def _call(self, method: str, path: str, **kw) -> dict:
        try:
            r = self.http.request(method, self.base + path, timeout=TIMEOUT,
                                  headers={"Authorization": f"Bearer {self.key}"}, **kw)
        except requests.RequestException as exc:
            raise TaggerLinkError("unreachable", f"BPM Tagger did not answer ({type(exc).__name__})") from None
        try:
            body = r.json()
        except ValueError:
            body = {}
        if r.status_code == 401:
            raise TaggerLinkError("bad_key", "BPM Tagger refused BPM_TAGGER_API_KEY (it needs the ingest scope)")
        body = body if isinstance(body, dict) else {}
        if r.status_code == 404 and not body.get("error"):
            raise TaggerLinkError("too_old", "this BPM Tagger has no account API yet (update it)")
        if r.status_code >= 400:
            raise TaggerLinkError(str(body.get("error") or "tagger_error"),
                                  str(body.get("message") or f"BPM Tagger answered {r.status_code}"),
                                  400 if r.status_code == 400 else 502)
        return body

    def accounts(self) -> list[dict]:
        return self._call("GET", "/api/v1/accounts").get("accounts") or []

    def claim(self, owner: str, tracks: list[dict]) -> list[dict]:
        return self._call("POST", "/api/v1/library-items", json={"for_owner": owner, "tracks": tracks}).get("results") or []


def owner_for(db, config: dict, user_id) -> tuple[Optional[str], Optional[str]]:
    """(BPM Tagger account, where it came from: ``manual`` | ``library_login``), or (None, None)."""
    if not user_id:
        return None, None
    user = db.get_user(int(user_id))
    if not user:
        return None, None
    manual = str((user.get("prefs") or {}).get("tagger_account") or "").strip()
    if manual:
        return manual, "manual"
    tagger = (config.get("bpm_tagger_url") or "").strip()
    login = db.get_user_subsonic(int(user_id))
    if tagger and login:
        from .wiring import default_subsonic_url
        if same_server(login.get("url") or default_subsonic_url(config), tagger):
            return login["username"], "library_login"
    return None, None


def owner_for_username(db, config: dict, username: Optional[str]) -> Optional[str]:
    if not username:
        return None
    row = db.get_user_credentials(username)
    return owner_for(db, config, row["id"])[0] if row else None


class ClaimSender:
    """Background pass over due claims, grouped per account. Never raises into the caller."""

    def __init__(self, config: dict, db, client_factory=None, clock=None):
        self.config, self.db = config, db
        self._client_factory = client_factory or (lambda: TaggerClient(self.config))
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self.last_error = ""
        self.last_run: Optional[str] = None
        self._stop, self._wake = threading.Event(), threading.Event()
        self._thread: Optional[threading.Thread] = None

    def run_once(self) -> dict:
        """Send every due claim once. Returns counts by outcome."""
        stats = {"added": 0, "final": 0, "retry": 0, "expired": 0}
        if not configured(self.config):
            return stats
        due = self.db.due_tagger_claims(now=self._clock())
        if not due:
            return stats
        try:
            client = self._client_factory()
        except TaggerLinkError as e:
            self.last_error = str(e)
            return stats
        by_owner: dict[str, list[dict]] = {}
        for c in due:
            by_owner.setdefault(c["owner"], []).append(c)
        cutoff = (self._clock() - timedelta(days=CLAIM_MAX_DAYS)).isoformat()
        self.last_error = ""
        for owner, claims in by_owner.items():
            for i in range(0, len(claims), CLAIM_BATCH):
                chunk = claims[i:i + CLAIM_BATCH]
                tracks = [{k: c[k] for k in ("isrc", "title", "artist") if c.get(k)} for c in chunk]
                try:
                    results = client.claim(owner, tracks)
                except TaggerLinkError as e:
                    self.last_error = str(e)
                    if e.code == "unknown_owner":            # the account was renamed or deleted there
                        for c in chunk:
                            self.db.settle_tagger_claim(c["id"], "failed", "unknown_owner")
                            stats["final"] += 1
                        continue
                    log.info("BPM Tagger claims for %s not sent: %s", owner, e.code)
                    for c in chunk:
                        self.db.retry_tagger_claim(c["id"], c["attempts"] + 1, retry_delay(c["attempts"] + 1), e.code)
                        stats["retry"] += 1
                    if e.code in ("unreachable", "bad_key", "too_old"):
                        return stats                          # every other account would fail the same way
                    continue
                for c, res in zip(chunk, results + [{}] * (len(chunk) - len(results))):
                    outcome = str(res.get("result") or "not_found")
                    if outcome in FINAL:
                        self.db.settle_tagger_claim(c["id"], "done", outcome)
                        stats["added" if outcome == "added" else "final"] += 1
                    elif (c.get("created_at") or "") < cutoff:
                        self.db.settle_tagger_claim(c["id"], "expired", outcome)
                        stats["expired"] += 1
                    else:
                        self.db.retry_tagger_claim(c["id"], c["attempts"] + 1, retry_delay(c["attempts"] + 1), outcome)
                        stats["retry"] += 1
        self.last_run = self._clock().isoformat()
        if stats["added"]:
            log.info("BPM Tagger: %d song(s) added to account libraries", stats["added"])
        return stats

    def status(self) -> dict:
        return {"configured": configured(self.config), "claims": self.db.tagger_claim_counts(),
                "last_run": self.last_run, "last_error": self.last_error}

    # ── the thread ────────────────────────────────────────────────────────────
    def request(self) -> None:
        self._wake.set()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="tagger-claims")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(5)

    def _run(self) -> None:
        if self._stop.wait(FIRST_WAIT):
            return
        while not self._stop.is_set():
            try:
                self.run_once()
            except Exception as exc:                       # never let the thread die
                self.last_error = f"{type(exc).__name__}"
                log.warning("BPM Tagger claim pass failed: %s", type(exc).__name__)
            self._wake.wait(IDLE_SECONDS)
            self._wake.clear()
