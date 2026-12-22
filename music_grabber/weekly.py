"""Listening insights: the week's numbers and the weeks before it, from the listens Wrapped already caches.

Weeks run Monday to Sunday (Europe/Lisbon, like the stats feed). Two calendar years are kept readable, this one and
the last, so there is always at least a year of weeks to look back on. A week still in progress is compared with the
same point of the week before, never with a whole one.
"""

from collections import Counter
from datetime import date, datetime, time, timedelta
from typing import Optional

from .text import normalize_artist
from .wrapped import DEFAULT_MS, artist_counts, compute, rank_tracks, window

WEEK = timedelta(days=7)
TOP_TRACKS = 10
NEW_AFTER = timedelta(days=90)       # "new to you" needs at least this much history before the week


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def bounds(start: date, tz) -> tuple[datetime, datetime]:
    """Local midnight to local midnight: 167 or 169 hours when the clocks change."""
    return datetime.combine(start, time(), tz), datetime.combine(start + WEEK, time(), tz)


def totals(rows: list[dict]) -> dict:
    return {"plays": len(rows), "minutes": round(sum(r.get("duration_ms") or DEFAULT_MS for r in rows) / 60000)}


def summarise(rows: list[dict], tz) -> list[dict]:
    """One line per week with plays, newest first: its totals and most played artist. Pure."""
    weeks: dict = {}
    for r in rows:
        weeks.setdefault(monday(datetime.fromtimestamp(r["listened_at"], tz).date()), []).append(r)
    out = []
    for start in sorted(weeks, reverse=True):
        plays, names = artist_counts(weeks[start])
        top = min(plays, key=lambda k: (-plays[k], k)) if plays else None
        out.append({"start": start.isoformat(), "end": (start + timedelta(days=6)).isoformat(), **totals(weeks[start]),
                    "top_artist": names[top] if top else ""})
    return out


class Weeks:
    """Reads weeks through a ``WrappedService``: its cache, its fetching and its clock."""

    def __init__(self, wrapped):
        self.w, self.db, self.tz = wrapped, wrapped.db, wrapped.tz
        self._lists: dict = {}

    def current(self) -> date:
        return monday(self.w.clock().astimezone(self.tz).date())

    def first(self) -> date:
        """The first whole week of last year."""
        d = date(self.w.clock().astimezone(self.tz).year - 1, 1, 1)
        return d if d.weekday() == 0 else monday(d) + WEEK

    def _sync(self, user: str, force: bool = False) -> dict:
        """Start whatever read is due; which of the two years can be used, and how the reads are doing."""
        year = self.w.clock().astimezone(self.tz).year
        ready, stamps, reading, fetched, error = set(), [], False, 0, ""
        for y in (year, year - 1):
            job = self.w.ensure(user, y, force and y == year) or {}
            reading = reading or job.get("state") == "running"
            fetched += job.get("fetched", 0) if job.get("state") == "running" else 0
            error = error or (job.get("error") or "" if job.get("state") == "error" else "")
            st = self.db.lb_year(user, y)
            if st and st["complete"]:
                ready.add(y)
                stamps.append(max(st["full_at"] or "", st["synced_at"] or ""))
        return {"ready": ready, "reading": reading, "fetched": fetched, "error": error, "stamps": tuple(stamps),
                "updated_at": stamps[0] if year in ready else ""}

    def _rows(self, user: str, start: datetime, end: datetime) -> list[dict]:
        return self.db.lb_listens(user, int(start.timestamp()), int(end.timestamp()))

    def _covered(self, start: date, ready: set) -> bool:
        return {start.year, (start + timedelta(days=6)).year} <= ready | {self.w.clock().astimezone(self.tz).year + 1}

    def listing(self, user: str, force: bool = False) -> dict:
        s = self._sync(user, force)
        out = {"current": self.current().isoformat(), "reading": s["reading"], "fetched": s["fetched"], "error": s["error"],
               "updated_at": s["updated_at"], "weeks": []}
        if not self._covered(self.current(), s["ready"]):
            return {"state": "error" if s["error"] and not s["reading"] else "fetching", **out}
        key = (s["stamps"], tuple(sorted(s["ready"])), self.current())
        hit = self._lists.get(user.casefold())
        if not hit or hit[0] != key or s["reading"]:            # a read in progress is adding listens
            begin = datetime.combine(self.first(), time(), self.tz)
            weeks = summarise(self._rows(user, begin, bounds(self.current(), self.tz)[1]), self.tz)
            hit = (key, [w for w in weeks if self._covered(date.fromisoformat(w["start"]), s["ready"])])
            self._lists[user.casefold()] = hit
        return {"state": "ready", **out, "weeks": hit[1]}

    def week(self, user: str, start: date) -> dict:
        s = self._sync(user)
        begin, end = bounds(start, self.tz)
        now = self.w.clock().astimezone(self.tz)
        running = start == self.current()
        out = {"start": start.isoformat(), "end": (start + timedelta(days=6)).isoformat(), "in_progress": running,
               "error": s["error"]}
        if not self._covered(start, s["ready"]):
            return {"state": "error" if s["error"] and not s["reading"] else "fetching", **out}
        rows = self._rows(user, begin, end)
        before = start - WEEK
        previous = None
        if before >= self.first() and self._covered(before, s["ready"]):
            b, e = bounds(before, self.tz)
            previous = totals(self._rows(user, b, min(e, now - WEEK) if running else e))
        stats = compute(rows, start.year, self.tz, self.db.artist_art(), self.db.wrapped_grabbed_keys())
        return {"state": "ready", **out, "stats": {**stats, "top_artists": stats.get("top_artists", [])[:5],
                                                  "top_albums": stats.get("top_albums", [])[:5]},
                "tracks": rank_tracks(rows, TOP_TRACKS), "previous": previous, "new": self._new(user, start, rows, s["ready"])}

    def _new(self, user: str, start: date, rows: list[dict], ready: set) -> Optional[dict]:
        """Artists of the week with no earlier play in the years read; None without enough history to say so."""
        years = sorted(y for y in ready if y <= start.year)
        if not rows or not years:
            return None
        since = window(years[0], self.tz)[0]
        begin = bounds(start, self.tz)[0]
        if begin - since < NEW_AFTER:
            return None
        known = set()
        for r in self.db.lb_artist_rows_before(user, int(begin.timestamp())):
            for name in [c for c in (r["credits"] or "").split("\x1f") if c] or [r["artist"] or ""]:
                known.add(normalize_artist(name) or name.casefold())
        plays, names = artist_counts(rows)
        fresh = Counter({k: c for k, c in plays.items() if k not in known})
        top = sorted(fresh.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
        return {"count": len(fresh), "since": since.date().isoformat(), "top": [{"name": names[k], "plays": c} for k, c in top]}
