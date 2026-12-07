"""Wrapped: a year of listening, read from ListenBrainz and summed up here.

A user's ListenBrainz name lives in their account preferences. Their listens for a year are fetched into the
local cache (``db/wrapped.py``) in the background, one page of 1000 a second as ListenBrainz asks, and the
numbers are computed from that cache on each request: they are cheap and always match what is cached.

* The current year opens on 1 December (Europe/Lisbon, like the stats feed); earlier years are always there.
* A past year is fetched in full once, and again in its first week (late scrobbles, imports), then never.
* The current year gets a full pass at most once a day (so a backfill of old plays shows up) and a top-up of
  the newest listens at most every half hour; a manual refresh forces a full pass.
"""

import logging
import threading
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from .listenbrainz import ListenBrainz, ListenBrainzError
from .stats import STATS_TZ
from .text import normalize_artist, normalize_title

log = logging.getLogger(__name__)

OPENS_MONTH = 12                     # the current year's Wrapped opens on 1 December
FINAL_AFTER = timedelta(days=7)      # a year is frozen a week after it ends
FULL_EVERY = timedelta(hours=24)
TOPUP_EVERY = timedelta(minutes=30)
YEARS_TTL = timedelta(hours=12)
DEFAULT_MS = 210_000                 # a listen without a duration counts as 3.5 minutes
TOP_ARTISTS, TOP_TRACKS, TOP_ALBUMS = 10, 10, 5
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def window(year: int, tz=STATS_TZ) -> tuple[datetime, datetime]:
    return datetime(year, 1, 1, tzinfo=tz), datetime(year + 1, 1, 1, tzinfo=tz)


def opens_on(year: int, tz=STATS_TZ) -> datetime:
    return datetime(year, OPENS_MONTH, 1, tzinfo=tz)


def is_open(year: int, now: datetime, tz=STATS_TZ) -> bool:
    return now >= opens_on(year, tz)


def _daypart(hour: int) -> str:
    return "morning" if 5 <= hour < 12 else "afternoon" if hour < 18 else "evening" if hour < 23 else "night"


def _top(counter: Counter, n: int) -> list:
    return sorted(counter.items(), key=lambda kv: (-kv[1], str(kv[0])))[:n]


def compute(rows: list[dict], year: int, tz=STATS_TZ, art: Optional[dict] = None,
            grabbed: tuple = (set(), set()), filed: int = 0) -> dict:
    """The year's numbers from cached listens (oldest first). Pure: no database, no network."""
    art = art or {}
    isrcs, pairs = grabbed
    out: dict = {"year": year, "total_listens": len(rows), "grabber": {"filed": filed, "plays": 0, "tracks": 0}}
    if not rows:
        return out
    names: dict = defaultdict(Counter)                   # key -> Counter of the spellings seen
    artist_plays, artist_ms = Counter(), Counter()
    track_plays, album_plays = Counter(), Counter()
    track_artist: dict = defaultdict(Counter)
    covers: dict = {}
    days, months, weekdays, hours = Counter(), [0] * 12, [0] * 7, [0] * 24
    per_day_track: Counter = Counter()
    grabbed_tracks: set = set()
    total_ms = estimated = grab_plays = 0
    for r in rows:
        at = datetime.fromtimestamp(r["listened_at"], tz)
        ms = r.get("duration_ms") or 0
        if not ms:
            ms, estimated = DEFAULT_MS, estimated + 1
        total_ms += ms
        credits = [c for c in (r.get("credits") or "").split("\x1f") if c] or [r.get("artist") or "Unknown artist"]
        for name in credits:
            key = ("a", normalize_artist(name) or name.casefold())
            names[key][name] += 1
            artist_plays[key] += 1
            artist_ms[key] += ms
        title, artist = r.get("title") or "Untitled", r.get("artist") or "Unknown artist"
        tkey = ("t", normalize_artist(artist), normalize_title(title) or title.casefold())
        names[tkey][title] += 1
        track_artist[tkey][artist] += 1
        track_plays[tkey] += 1
        if r.get("cover_url"):
            covers.setdefault(tkey, r["cover_url"])
        if r.get("release"):
            akey = ("r", normalize_artist(credits[0]) or credits[0].casefold(), r["release"].casefold())
            names[akey][r["release"]] += 1
            track_artist[akey][credits[0]] += 1          # the album's main artist, not a feature
            album_plays[akey] += 1
            if r.get("cover_url"):
                covers.setdefault(akey, r["cover_url"])
        if (r.get("isrc") and r["isrc"] in isrcs) or (tkey[1], tkey[2]) in pairs:
            grab_plays += 1
            grabbed_tracks.add(tkey)
        d = at.date()
        days[d] += 1
        months[at.month - 1] += 1
        weekdays[at.weekday()] += 1
        hours[at.hour] += 1
        per_day_track[(d, tkey)] += 1

    name = lambda k: names[k].most_common(1)[0][0]       # noqa: E731
    by = lambda k: track_artist[k].most_common(1)[0][0]  # noqa: E731
    top_artists = []
    for k, n in _top(artist_plays, TOP_ARTISTS):
        a = art.get(k[1]) or {}
        top_artists.append({"name": name(k), "plays": n, "minutes": round(artist_ms[k] / 60000),
                            "image_url": a.get("image_url") or "", "dz_id": a.get("dz_id") or ""})
    top_tracks = [{"title": name(k), "artist": by(k), "plays": n, "cover_url": covers.get(k, ""), "grabbed": k in grabbed_tracks}
                  for k, n in _top(track_plays, TOP_TRACKS)]
    top_albums = [{"title": name(k), "artist": by(k), "plays": n, "cover_url": covers.get(k, "")}
                  for k, n in _top(album_plays, TOP_ALBUMS)]

    ordered = sorted(days)
    best, run, start, best_span = 1, 1, ordered[0], (ordered[0], ordered[0])
    for prev, cur in zip(ordered, ordered[1:]):
        run = run + 1 if cur - prev == timedelta(days=1) else 1
        if run == 1:
            start = cur
        if run > best:
            best, best_span = run, (start, cur)
    busiest = max(days.items(), key=lambda kv: (kv[1], kv[0]))
    (rep_day, rep_key), rep_n = max(per_day_track.items(), key=lambda kv: (kv[1], kv[0][0]))
    peak_hour = max(range(24), key=lambda h: (hours[h], -h))
    first = rows[0]
    out.update({
        "minutes": round(total_ms / 60000),
        "minutes_estimated": estimated > len(rows) // 10,
        "tracks": len(track_plays), "artists": len(artist_plays), "albums": len(album_plays),
        "days_listened": len(days),
        "first_day": ordered[0].isoformat(), "last_day": ordered[-1].isoformat(),
        "top_artists": top_artists, "top_tracks": top_tracks, "top_albums": top_albums,
        "months": months, "weekdays": weekdays, "hours": hours,
        "peak_weekday": WEEKDAYS[max(range(7), key=lambda i: (weekdays[i], -i))],
        "peak_hour": peak_hour, "daypart": _daypart(peak_hour),
        "busiest_day": {"date": busiest[0].isoformat(), "plays": busiest[1]},
        "streak": {"days": best, "start": best_span[0].isoformat(), "end": best_span[1].isoformat()},
        "on_repeat": {"title": name(rep_key), "artist": by(rep_key), "plays": rep_n, "date": rep_day.isoformat()},
        "first_listen": {"title": first.get("title") or "Untitled", "artist": first.get("artist") or "",
                         "at": datetime.fromtimestamp(first["listened_at"], tz).isoformat()},
    })
    out["grabber"].update({"plays": grab_plays, "tracks": len(grabbed_tracks),
                           "top_tracks": sum(1 for t in top_tracks if t["grabbed"])})
    return out


class WrappedService:
    """Fetches and caches listens per (ListenBrainz user, year) on background threads."""

    def __init__(self, db, lb: Optional[ListenBrainz] = None, tz=STATS_TZ, clock: Optional[Callable] = None,
                 spawn: Optional[Callable] = None):
        self.db, self.lb, self.tz = db, lb or ListenBrainz(), tz
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self._spawn = spawn or (lambda fn: threading.Thread(target=fn, daemon=True, name="wrapped-sync").start())
        self._jobs: dict = {}
        self._years: dict = {}
        self._lock = threading.Lock()

    # ── which years ───────────────────────────────────────────────────────────
    def years(self, user: str) -> dict:
        """The years this user can open, newest first, and when the current one opens."""
        now = self.clock()
        current = now.astimezone(self.tz).year
        known = self._listen_years(user)
        years = set(known) | set(self.db.lb_complete_years(user))
        if is_open(current, now, self.tz):
            years.add(current)
        return {"years": sorted((y for y in years if y < current or is_open(y, now, self.tz)), reverse=True),
                "current_year": current, "current_opens": opens_on(current, self.tz).date().isoformat(),
                "current_open": is_open(current, now, self.tz)}

    def _listen_years(self, user: str) -> list[int]:
        key, now = user.casefold(), self.clock()
        hit = self._years.get(key)
        if hit and now - hit[0] < YEARS_TTL:
            return hit[1]
        try:
            years = self.lb.listen_years(user, self.tz)
        except ListenBrainzError as exc:
            if exc.not_found:
                raise
            log.info("ListenBrainz years for %s: %s", user, exc)
            return hit[1] if hit else []
        if years is None:                    # not calculated yet: ask again later, keep what we had
            return hit[1] if hit else []
        self._years[key] = (now, years)
        return years

    # ── fetching ──────────────────────────────────────────────────────────────
    def _due(self, user: str, year: int, force: bool) -> Optional[str]:
        st = self.db.lb_year(user, year)
        now = self.clock()
        if force or not st or not st["complete"]:
            return "full"
        if st["final"]:
            return None
        stamp = lambda s: datetime.fromisoformat(s) if s else datetime.min.replace(tzinfo=timezone.utc)  # noqa: E731
        if now >= window(year, self.tz)[1] + FINAL_AFTER or now - stamp(st["full_at"]) >= FULL_EVERY:
            return "full"
        if now - stamp(st["synced_at"]) >= TOPUP_EVERY:
            return "topup"
        return None

    def ensure(self, user: str, year: int, force: bool = False) -> Optional[dict]:
        """Start a fetch when one is due and none is running; the running job's state, or None."""
        key = (user.casefold(), year)
        with self._lock:
            job = self._jobs.get(key)
            if job and job["state"] == "running":
                return dict(job)
            mode = self._due(user, year, force)
            if not mode:
                return dict(job) if job else None
            job = self._jobs[key] = {"state": "running", "mode": mode, "fetched": 0, "error": ""}
        self._spawn(lambda: self._run(user, year, mode, job))
        return dict(job)

    def _run(self, user: str, year: int, mode: str, job: dict) -> None:
        try:
            self._fetch(user, year, mode, job)
            job["state"] = "done"
        except ListenBrainzError as exc:
            job.update(state="error", error=str(exc))
        except Exception as exc:  # pragma: no cover - a bug must not kill the thread silently
            log.exception("Wrapped fetch for %s %s failed", user, year)
            job.update(state="error", error=f"{type(exc).__name__}: {exc}")

    def _fetch(self, user: str, year: int, mode: str, job: dict) -> None:
        start_dt, end_dt = window(year, self.tz)
        start, end = int(start_dt.timestamp()), int(end_dt.timestamp())
        now = self.clock()
        top = min(end, int(now.timestamp()) + 60)
        stop = start if mode == "full" else max(start, self.db.lb_newest(user, start, end) or start)
        seen: set = set()
        max_ts = top
        while True:
            page = self.lb.listens(user, max_ts)
            if not page:
                break
            keys = {(r["listened_at"], r["msid"]) for r in page}
            fresh = keys - seen
            seen |= keys
            rows = [r for r in page if start <= r["listened_at"] < end]
            self.db.lb_save_listens(user, rows)
            job["fetched"] += len([r for r in rows if (r["listened_at"], r["msid"]) in fresh])
            oldest = min(r["listened_at"] for r in page)
            if oldest < stop or (mode == "topup" and oldest <= stop):
                break
            # max_ts is exclusive: oldest + 1 picks up listens that share the boundary second; when a whole
            # page was already seen (more than a page of listens in one second), step past it instead.
            max_ts = oldest + 1 if fresh and oldest + 1 < max_ts else oldest
        stamp = now.isoformat()
        if mode == "full":
            self.db.lb_prune(user, start, top, {k for k in seen if start <= k[0] < top})
            self.db.lb_set_year(user, year, complete=1, full_at=stamp, synced_at=stamp,
                                final=int(now >= end_dt + FINAL_AFTER))
        else:
            self.db.lb_set_year(user, year, synced_at=stamp)

    # ── the page ──────────────────────────────────────────────────────────────
    def year(self, user: str, year: int, force: bool = False) -> dict:
        job = self.ensure(user, year, force)
        st = self.db.lb_year(user, year)
        running = bool(job and job["state"] == "running")
        error = job["error"] if job and job["state"] == "error" else ""
        if not st or not st["complete"]:
            return {"state": "error" if error else "fetching", "fetched": (job or {}).get("fetched", 0), "error": error}
        start_dt, end_dt = window(year, self.tz)
        rows = self.db.lb_listens(user, int(start_dt.timestamp()), int(end_dt.timestamp()))
        filed = self.db.wrapped_grabbed_count(start_dt.astimezone(timezone.utc).isoformat(),
                                              end_dt.astimezone(timezone.utc).isoformat())
        data = compute(rows, year, self.tz, self.db.artist_art(), self.db.wrapped_grabbed_keys(), filed)
        return {"state": "ready", "refreshing": running, "error": error, "updated_at": max(st["full_at"] or "", st["synced_at"] or ""), "final": bool(st["final"]), "wrapped": data}
