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

from . import wrapped_more as more
from .listenbrainz import ListenBrainz, ListenBrainzError
from .musicbrainz import MusicBrainz, MusicBrainzError
from .stats import STATS_TZ
from .text import normalize_artist, normalize_title

log = logging.getLogger(__name__)

OPENS_MONTH = 12                     # the current year's Wrapped opens on 1 December
FINAL_AFTER = timedelta(days=7)      # a year is frozen a week after it ends
FULL_EVERY = timedelta(hours=24)
TOPUP_EVERY = timedelta(minutes=30)
YEARS_TTL = timedelta(hours=12)
RETRY_AFTER = timedelta(minutes=1)   # a failed read is reported this long before a visit starts another
CACHE_VERSION = 2                    # 2: listens carry artist MBIDs (for fan ranks); older caches are re-read
MORE_VERSION = 1                     # bump to look up the extra cards' data again for every cached year
FAN_CANDIDATES = 8                   # top artists whose ListenBrainz listener ranks are looked up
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


def track_key(r: dict) -> tuple:
    """How a listen is counted as a track: the same artist and title, however they were spelled."""
    title, artist = r.get("title") or "Untitled", r.get("artist") or "Unknown artist"
    return ("t", normalize_artist(artist), normalize_title(title) or title.casefold())


def rank_tracks(rows: list[dict], n: int) -> list[dict]:
    """The ``n`` most played tracks, ranked as the Top tracks card ranks them, with what a library match needs:
    the most common spelling, album, length and ISRC among their listens. Pure."""
    plays, seen = Counter(), defaultdict(lambda: defaultdict(Counter))
    covers: dict = {}
    for r in rows:
        k = track_key(r)
        plays[k] += 1
        f = seen[k]
        f["title"][r.get("title") or "Untitled"] += 1
        f["artist"][r.get("artist") or "Unknown artist"] += 1
        for col in ("release", "isrc", "duration_ms"):
            if r.get(col):
                f[col][r[col]] += 1
        if r.get("cover_url"):
            covers.setdefault(k, r["cover_url"])
    top = lambda f, col, empty="": f[col].most_common(1)[0][0] if f[col] else empty   # noqa: E731
    return [{"title": top(seen[k], "title"), "artist": top(seen[k], "artist"), "plays": c,
             "album": top(seen[k], "release"), "isrc": top(seen[k], "isrc"), "duration_ms": top(seen[k], "duration_ms", None),
             "cover_url": covers.get(k, "")} for k, c in _top(plays, n)]


def compute(rows: list[dict], year: int, tz=STATS_TZ, art: Optional[dict] = None,
            grabbed: tuple = (set(), set()), filed: int = 0) -> dict:
    """The year's numbers from cached listens (oldest first). Pure: no database, no network."""
    art = art or {}
    isrcs, pairs = grabbed
    out: dict = {"year": year, "total_listens": len(rows), "grabber": {"filed": filed, "plays": 0, "tracks": 0}}
    if not rows:
        return out
    names: dict = defaultdict(Counter)                   # key -> Counter of the spellings seen
    mbids: dict = defaultdict(Counter)                   # artist key -> Counter of MusicBrainz ids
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
        ids = (r.get("artist_mbids") or "").split("\x1f")
        for i, name in enumerate(credits):
            key = ("a", normalize_artist(name) or name.casefold())
            names[key][name] += 1
            if i < len(ids) and ids[i]:
                mbids[key][ids[i]] += 1
            artist_plays[key] += 1
            artist_ms[key] += ms
        title, artist = r.get("title") or "Untitled", r.get("artist") or "Unknown artist"
        tkey = track_key(r)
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
                            "image_url": a.get("image_url") or "", "dz_id": a.get("dz_id") or "",
                            "mbid": mbids[k].most_common(1)[0][0] if mbids[k] else ""})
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


def artist_counts(rows: list[dict]) -> tuple[Counter, dict]:
    """Plays per artist key, and a display name per key (for comparing two people's years)."""
    plays, shown = Counter(), {}
    for r in rows:
        for name in [c for c in (r.get("credits") or "").split("\x1f") if c] or [r.get("artist") or ""]:
            if name:
                key = normalize_artist(name) or name.casefold()
                plays[key] += 1
                shown.setdefault(key, name)
    return plays, shown


def taste_match(a: Counter, b: Counter, names: dict, shared: int = 3) -> dict:
    """Cosine similarity of two artist play counts (0..1) and the artists both played most."""
    common = set(a) & set(b)
    dot = sum(a[k] * b[k] for k in common)
    norm = (sum(v * v for v in a.values()) ** 0.5) * (sum(v * v for v in b.values()) ** 0.5)
    ta, tb = max(1, sum(a.values())), max(1, sum(b.values()))
    both = sorted(common, key=lambda k: (-min(a[k] / ta, b[k] / tb), k))
    return {"similarity": round(dot / norm, 3) if norm else 0.0, "shared": [names.get(k, k) for k in both[:shared]],
            "shared_count": len(common)}


def pick_fan(fans: list[dict]) -> Optional[dict]:
    """The artist you are the biggest fan of: your best rank among their top listeners, else your biggest share."""
    ranked = [f for f in fans if f.get("rank")]
    if ranked:
        return min(ranked, key=lambda f: (f["rank"], -(f.get("share") or 0)))
    shared = [f for f in fans if f.get("share")]
    return max(shared, key=lambda f: f["share"]) if shared else None


class WrappedService:
    """Fetches and caches listens per (ListenBrainz user, year) on background threads."""

    def __init__(self, db, lb: Optional[ListenBrainz] = None, tz=STATS_TZ, clock: Optional[Callable] = None,
                 spawn: Optional[Callable] = None, mb: Optional[MusicBrainz] = None):
        self.db, self.lb, self.tz = db, lb or ListenBrainz(), tz
        self.mb = mb or MusicBrainz()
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
        if force or not st or not st["complete"] or (st.get("version") or 0) < CACHE_VERSION:
            return "full"
        if st["final"]:
            return None
        stamp = lambda s: datetime.fromisoformat(s) if s else datetime.min.replace(tzinfo=timezone.utc)  # noqa: E731
        if now >= window(year, self.tz)[1] + FINAL_AFTER or now - stamp(st["full_at"]) >= FULL_EVERY:
            return "full"
        if now - stamp(st["synced_at"]) >= TOPUP_EVERY:
            return "topup"
        return None

    def ensure(self, user: str, year: int, force: bool = False, extras: bool = True) -> Optional[dict]:
        """Start a fetch when one is due and none is running; the running job's state, or None. ``extras=False``
        (an earlier year read only for Discoveries) skips the fan ranks and the extra cards' lookups."""
        key = (user.casefold(), year)
        with self._lock:
            job = self._jobs.get(key)
            if job and job["state"] == "running":
                return dict(job)
            if job and job["state"] == "error" and not force and self.clock() - job["at"] < RETRY_AFTER:
                return dict(job)                 # pages poll: starting over at once would hide the error for good
            mode = self._due(user, year, force)
            if not mode:
                return dict(job) if job else None
            job = self._jobs[key] = {"state": "running", "mode": mode, "fetched": 0, "error": "", "extras": extras}
        self._spawn(lambda: self._run(user, year, mode, job))
        return dict(job)

    def _run(self, user: str, year: int, mode: str, job: dict) -> None:
        try:
            self._fetch(user, year, mode, job)
            job["state"] = "done"
        except ListenBrainzError as exc:
            job.update(at=self.clock(), error=str(exc), state="error")
        except Exception as exc:  # pragma: no cover - a bug must not kill the thread silently
            log.exception("Wrapped fetch for %s %s failed", user, year)
            job.update(at=self.clock(), error=f"{type(exc).__name__}: {exc}", state="error")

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
            self.db.lb_set_year(user, year, complete=1, full_at=stamp, synced_at=stamp, version=CACHE_VERSION,
                                final=int(now >= end_dt + FINAL_AFTER))
            if job.get("extras", True):
                self._fetch_extras(user, year, now)
                self._enrich(user, year, now)
        else:
            self.db.lb_set_year(user, year, synced_at=stamp)

    def stats_range(self, year: int) -> str:
        """The ListenBrainz statistics range that covers ``year``: they only come relative to today."""
        current = self.clock().astimezone(self.tz).year
        return "this_year" if year == current else "year" if year == current - 1 else "all_time"

    def _fetch_extras(self, user: str, year: int, now: datetime) -> None:
        """Listener ranks for your top artists and ListenBrainz's similar users. Best effort: a failure keeps
        what was fetched before."""
        start_dt, end_dt = window(year, self.tz)
        rows = self.db.lb_listens(user, int(start_dt.timestamp()), int(end_dt.timestamp()))
        top = [a for a in compute(rows, year, self.tz).get("top_artists", []) if a.get("mbid")][:FAN_CANDIDATES]
        rng = self.stats_range(year)
        old = self.db.lb_extras(user, year) or {}
        me = user.casefold()
        fans, similar = [], old.get("similar", [])
        try:
            for a in top:
                payload = self.lb.artist_listeners(a["mbid"], rng)
                if not payload:
                    continue
                listeners = payload.get("listeners") or []
                pos = next((i for i, x in enumerate(listeners) if str(x.get("user_name", "")).casefold() == me), None)
                plays = a["plays"] if rng != "all_time" else (listeners[pos].get("listen_count") if pos is not None else None)
                total = payload.get("total_listen_count") or 0
                fans.append({"name": a["name"], "mbid": a["mbid"], "rank": pos + 1 if pos is not None else None,
                             "listeners": payload.get("total_user_count") or 0, "plays": plays,
                             "share": round(plays / total, 4) if plays and total else None, "range": rng})
            similar = self.lb.similar_users(user)[:5]
        except ListenBrainzError as exc:
            log.info("Wrapped extras for %s %s: %s", user, year, exc)
            fans = fans or old.get("fans", [])
        self.db.lb_set_extras(user, year, {"range": rng, "fans": fans, "similar": similar}, now.isoformat())

    # ── the extra cards ───────────────────────────────────────────────────────
    def _enrich(self, user: str, year: int, now: datetime) -> None:
        """Look up what the extra cards need (best effort; what was found is kept): genres, release years and areas
        of the year's recordings (ListenBrainz), the language of the most played releases (MusicBrainz, one a
        second), and your taste twin's top songs. Recording data is shared by every user and year."""
        start_dt, end_dt = window(year, self.tz)
        rows = self.db.lb_listens(user, int(start_dt.timestamp()), int(end_dt.timestamp()))
        stamp = now.isoformat()
        plays = Counter(r["recording_mbid"] for r in rows if r.get("recording_mbid"))
        wanted = [m for m, _ in plays.most_common(more.METADATA_MAX)]
        have = self.db.lb_recordings(wanted)
        missing = [m for m in wanted if m not in have]
        extras = self.db.lb_extras(user, year) or {}
        try:
            if missing:
                got = self.lb.recording_metadata(missing)
                found = {m: more.compact(got[m]) if m in got else {} for m in missing}   # unknown ones are not asked again
                self.db.lb_save_recordings(found, stamp)
                have.update(found)
            releases = [rel for rel, _ in more.release_plays(rows, have).most_common(more.LANGUAGE_RELEASES)]
            known = self.db.mb_languages(releases)
            for rel in (x for x in releases if x not in known):
                self.db.mb_save_language(rel, self.mb.release_language(rel) or "", stamp)
            twin = (extras.get("similar") or [None])[0]
            if twin and twin.get("user_name"):
                recs = self.lb.user_recordings(twin["user_name"], self.stats_range(year), 100)
                extras["soulmate"] = more.soulmate(twin, recs or [], rows)
            extras["more_version"] = MORE_VERSION
        except (ListenBrainzError, MusicBrainzError) as exc:
            log.info("Wrapped extra cards for %s %s: %s", user, year, exc)
        self.db.lb_set_extras(user, year, extras, stamp)

    def enrich_later(self, user: str, year: int) -> bool:
        """Start the extra cards' lookups for a year cached before they existed; True while they run."""
        key = ("enrich", user.casefold(), year)
        with self._lock:
            job = self._jobs.get(key)
            if job and job["state"] == "running":
                return True
            if job:                              # tried once this run: not again on every visit
                return False
            job = self._jobs[key] = {"state": "running"}

        def run():
            try:
                self._enrich(user, year, self.clock())
            except Exception:  # pragma: no cover - a bug must not kill the thread silently
                log.exception("Wrapped extra cards for %s %s failed", user, year)
            job["state"] = "done"
        self._spawn(run)
        return job["state"] == "running"

    def discoveries(self, user: str, year: int, rows: list[dict]) -> Optional[dict]:
        """Artists new to you this year: needs every earlier year read. Starts reading the missing ones (without
        their extras) and says it is pending until they are; None when ListenBrainz cannot say which years exist."""
        try:
            known = self._listen_years(user)
        except ListenBrainzError:
            return None
        if not known:
            return None
        missing = lambda: [y for y in known if y < year and not (self.db.lb_year(user, y) or {}).get("complete")]  # noqa: E731
        for y in missing():
            self.ensure(user, y, extras=False)
        pending = missing()
        if pending:
            return {"pending": True, "years_left": len(pending)}
        return more.discoveries(rows, self.db.lb_artist_rows_before(user, int(window(year, self.tz)[0].timestamp())))

    def more_cards(self, user: str, year: int, rows: list[dict], extras: dict) -> dict:
        recs = self.db.lb_recordings(r.get("recording_mbid") for r in rows)
        langs = self.db.mb_languages(more.release_plays(rows, recs))
        enriching = (extras.get("more_version") or 0) < MORE_VERSION and self.enrich_later(user, year)
        return {"enriching": enriching, "sessions": more.sessions(rows, self.tz), "discoveries": self.discoveries(user, year, rows),
                "genres": more.genres(rows, recs), "sonic": more.sonic(rows, recs, year), "places": more.places(rows, recs),
                "languages": more.languages(rows, recs, langs), "soulmate": extras.get("soulmate")}

    def household(self, user: str, year: int, rows: list[dict], others) -> list[dict]:
        """How close your year was to the other accounts here (those with a ListenBrainz name). Someone whose
        year is not read yet starts reading and shows up on a later visit."""
        mine, names = artist_counts(rows)
        out = []
        start_dt, end_dt = window(year, self.tz)
        for account, lb_user in others:
            if not lb_user or lb_user.casefold() == user.casefold():
                continue
            st = self.db.lb_year(lb_user, year)
            if not st or not st["complete"]:
                self.ensure(lb_user, year)
                continue
            theirs, their_names = artist_counts(self.db.lb_listens(lb_user, int(start_dt.timestamp()), int(end_dt.timestamp())))
            if theirs:
                out.append({"account": account, **taste_match(mine, theirs, {**their_names, **names})})
        return sorted(out, key=lambda m: -m["similarity"])

    def top_tracks(self, user: str, year: int, n: int) -> Optional[list[dict]]:
        """The year's ``n`` most played tracks, or None while the year is still being read."""
        self.ensure(user, year)
        st = self.db.lb_year(user, year)
        if not st or not st["complete"]:
            return None
        start_dt, end_dt = window(year, self.tz)
        return rank_tracks(self.db.lb_listens(user, int(start_dt.timestamp()), int(end_dt.timestamp())), n)

    # ── the page ──────────────────────────────────────────────────────────────
    def year(self, user: str, year: int, force: bool = False, others=()) -> dict:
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
        extras = self.db.lb_extras(user, year) or {}
        data["social"] = {"fan": pick_fan(extras.get("fans", [])), "fans": extras.get("fans", []),
                          "range": extras.get("range", self.stats_range(year)),
                          "similar_users": extras.get("similar", [])[:3],
                          "household": self.household(user, year, rows, others) if rows else []}
        data["more"] = self.more_cards(user, year, rows, extras) if rows else None
        return {"state": "ready", "refreshing": running, "error": error, "updated_at": max(st["full_at"] or "", st["synced_at"] or ""), "final": bool(st["final"]), "wrapped": data}
