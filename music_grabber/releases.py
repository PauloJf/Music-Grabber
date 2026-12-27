"""The background pass behind New releases and the suggestions (docs/plans/integration-and-suggestions.md, part 2).

Never on page view: pick your artists (library artists with a few tracks, artists on watched playlists),
map each to an artist of the catalogue (catalog.py: Deezer, or the open one), then read each mapped artist's albums, and (when suggestions are on) the
related artists of your top artists, what you starred, what you played lately and songs to try. Mapping is conservative: a track's ISRC
names its artist exactly, a name search is accepted only when the normalised name is equal, and
"no confident match" is remembered (and shown nowhere) rather than guessed. Every failure leaves
the cache as it was. Everything is switchable at runtime: ``releases_enabled`` (the whole thing),
``suggest_gaps``, ``suggest_artists``, ``suggest_songs``, ``suggest_stars`` and ``suggest_plays``.
"""

import logging
import threading
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from itertools import zip_longest
from typing import Optional

from . import taste
from .catalog import Catalog, CatalogError
from .deezer_catalog import NotThere
from .id_bridge import IdBridge
from .listenbrainz import ListenBrainz, ListenBrainzError, clean_user
from .notify import Notifier
from .subsonic import SubsonicError, call
from .suggest import seeds, unmeasured
from .taste import PLAY_DAYS
from .text import normalize_artist, normalize_title
from .wiring import default_subsonic_url

log = logging.getLogger(__name__)

MIN_OWNED_TRACKS = 3          # library tracks that make an artist "yours"
MIN_PLAYLIST_TRACKS = 2       # ... or tracks on watched playlists
NEW_DAYS = 90                 # how far back the feed looks by default
KEEP_DAYS = 180               # releases older than this are not kept in the "new" cache
MAP_BATCH = 40                # artists mapped per pass (a big library takes a few passes)
POLL_BATCH = 60               # artists whose albums are read per pass
RELATED_BATCH = 15            # artists whose related list is read per pass
RELATED_DAYS = 7
ART_MAP_BATCH = 40            # artists outside the "yours" rule matched per pass, for photos and covers only
ART_POLL_BATCH = 60           # ... and their albums read per pass (once each)
LENGTH_BATCH = 60             # albums you have part of whose length is asked per pass
PHOTO_BATCH = 40              # artists whose photo is looked up per pass (only ones matched before photos were kept)
NOTIFY_DAYS = 30              # a release older than this is never announced, even if never seen before
RETRY_UNMAPPED_DAYS = 30
FAILURES_BEFORE_GIVING_UP = 3
LISTEN_PAGES = 3              # pages of 1000 listens read per account
PLAYED_MAPPED = 40            # most played artists per account that are matched even when not in the library
SONGS_HOURS = 20              # how long an account's suggested songs are kept
SONGS_ENOUGH = 15             # with fewer than this, look again after an hour
SONGS_KEPT = 60               # ... how many, from how many recommendations and artist mixes, and how many per artist
SONGS_LOOKED_UP = 40
MIX_SEEDS = 8
SONGS_PER_ARTIST = 2
IDLE_SECONDS = 300            # how often the thread looks up: at its switch, and at whether Deezer still answers
MOVING_SECONDS = 20           # ... and between batches while Deezer ids are being saved or moved (id_bridge.py)


def _stamp(days: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


class ReleaseTracker:
    def __init__(self, config: dict, db, lb: Optional[ListenBrainz] = None):
        self.config, self.db, self.lb = config, db, lb or ListenBrainz()
        self.cat = Catalog(config, db, background=True)
        self.bridge = IdBridge(db, self.cat)
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self.last_run: Optional[str] = None
        self.last_error = ""
        self.more_to_do = False

    @property
    def refresh_hours(self) -> float:
        return max(0.25, float(self.config.get("releases_refresh_hours") or 24))

    # ── one pass ──────────────────────────────────────────────────────────────
    def map_artist(self, cand: dict) -> tuple[Optional[str], float, str, str]:
        """(artist id | None, confidence, how, photo url). May raise CatalogError (the catalogue is unreachable)."""
        return self.cat.match_artist(cand)

    def refresh(self, force: bool = False) -> dict:
        """One pass. Returns what it did; never raises."""
        if not self._lock.acquire(blocking=False):
            return {"ok": False, "skipped": "a refresh is already running"}
        try:
            return self._pass(force)
        except Exception as exc:                                    # a bad pass must not kill the thread
            log.exception("release refresh failed")
            self.last_error = type(exc).__name__
            return {"ok": False, "error": self.last_error}
        finally:
            self._lock.release()

    def _pass(self, force: bool) -> dict:
        cands = self.db.candidate_artists(MIN_OWNED_TRACKS, MIN_PLAYLIST_TRACKS)
        stats = {"ok": True, "artists": len(cands), "mapped_now": 0, "polled": 0, "related": 0, "failed": 0}
        retry_before = _stamp(RETRY_UNMAPPED_DAYS)
        for c in cands:                                            # keep what we know; add rows for new artists
            if self.db.get_artist_map(c["norm"]) is None:
                self.db.save_artist_map(c["norm"], c["name"], None, 0.0, "pending", active=True)
        self.db.set_active_artists(c["norm"] for c in cands)

        failures = 0
        need = [c for c in cands if self._needs_mapping(c, retry_before)]
        self.more_to_do = len(need) > MAP_BATCH
        for c in need[:MAP_BATCH]:
            try:
                dz_id, conf, how, image = self.map_artist(c)
            except CatalogError as exc:
                failures += 1
                self.last_error = str(exc)
                stats["failed"] += 1
                if failures >= FAILURES_BEFORE_GIVING_UP:
                    break
                continue
            failures = 0                                           # it answers: only failures in a row mean it is down
            self.db.save_artist_map(c["norm"], c["name"], dz_id, conf, how, active=True, image_url=image)
            stats["mapped_now"] += 1

        failures = 0
        stale = _stamp(0) if force else _stamp(self.refresh_hours * 0.9 / 24)
        due = self.db.artists_to_poll(stale, POLL_BATCH + 1, self.cat.open_now())
        self.more_to_do = self.more_to_do or len(due) > POLL_BATCH
        cutoff = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).date().isoformat()
        for a in due[:POLL_BATCH]:
            try:
                albums = self.cat.artist_albums(a["id"])
            except NotThere:                                       # gone from the catalogue: not first in line for ever
                failures = 0
                self.db.mark_checked(a["id"], a["name"])
                continue
            except CatalogError as exc:
                failures += 1
                self.last_error = str(exc)
                stats["failed"] += 1
                if failures >= FAILURES_BEFORE_GIVING_UP:
                    break
                continue
            failures = 0
            self.db.save_albums(a["id"], a["name"], albums)
            self.db.save_releases(a["id"], a["name"], [x for x in albums if (x.get("release_date") or "") >= cutoff])
            stats["polled"] += 1

        if self.config.get("suggest_gaps", True):
            self._read_lengths(stats)
        self._read_library_art(cands, retry_before, stats)
        self._read_photos(stats)
        if not self.cat.open_now() and self.db.artists_missing_image(1):
            self.more_to_do = True
        if self.config.get("suggest_stars", True):
            self._read_stars()
        if self.config.get("suggest_plays", True):
            self._read_plays()
            self._map_played(retry_before, stats)
        if self.config.get("suggest_artists", True):
            self._read_related(stats, force)
        if self.config.get("suggest_songs", True):
            self._read_songs(stats, force)
        if self.config.get("releases_notify"):
            stats["notified"] = self._notify()
        stats["ok"] = stats["failed"] == 0                         # a partial pass is reported, and retried next time
        if stats["ok"]:
            self.last_error = ""
        self.last_run = datetime.now(timezone.utc).isoformat()
        log.info("New releases: %s", stats)
        return stats

    def _read_lengths(self, stats: dict) -> None:
        """How long the albums are that you have songs of: Deezer's lists of an artist's albums don't say."""
        if self.cat.open_now():
            return
        need, failures = unmeasured(self.db), 0
        self.more_to_do = self.more_to_do or len(need) > LENGTH_BATCH
        for ref in need[:LENGTH_BATCH]:
            try:
                self.db.save_album_length(ref, self.cat.album_length(ref) or 0)
                failures = 0
            except NotThere:
                self.db.save_album_length(ref, 0)
            except CatalogError as exc:
                failures += 1
                self.last_error = str(exc)
                stats["failed"] += 1
                if failures >= FAILURES_BEFORE_GIVING_UP:
                    break

    def _notify(self) -> int:
        """One ntfy ping for releases not announced yet. The first time this runs everything already known
        is marked as announced without a ping (the back catalogue is not news). Best effort: a failed
        ping is logged by the Notifier and not retried. Returns how many releases were announced."""
        if not self.db.notify_baseline_done():
            self.db.mark_notified([r["dz_album_id"] for r in self.db.unnotified_releases("0000")])
            self.db.set_notify_baseline()
            return 0
        rows = self.db.unnotified_releases(_stamp(NOTIFY_DAYS)[:10])
        if not rows:
            return 0
        notifier = Notifier.from_config(self.config)
        if notifier:
            lines = [f"{r['artist_name']}: {r['title']} ({r['release_date']})" for r in rows[:8]]
            if len(rows) > 8:
                lines.append(f"and {len(rows) - 8} more")
            base = (self.config.get("ui_public_url") or "").rstrip("/")
            notifier.send_grabber(f"{len(rows)} new release{'s' if len(rows) != 1 else ''} from your artists",
                                  "\n".join(lines), click_url=f"{base}/releases" if base else "",
                                  tags="musical_note")
        self.db.mark_notified([r["dz_album_id"] for r in rows])
        return len(rows)

    def _read_library_art(self, active: list, retry_before: str, stats: dict) -> None:
        """Photos and covers for the rest of the library: artists with too few tracks to count for New releases and
        suggestions. They are matched on Deezer and their albums read once (for covers), kept inactive so they never
        reach the feed or the suggestions."""
        active_norms = {c["norm"] for c in active}
        rest = [c for c in self.db.candidate_artists(1, 10 ** 9) if c["norm"] not in active_norms]
        need = [c for c in rest if self._needs_mapping(c, retry_before)]
        failures = 0
        for c in need[:ART_MAP_BATCH]:
            try:
                dz_id, conf, how, image = self.map_artist(c)
            except CatalogError as exc:
                failures += 1
                self.last_error = str(exc)
                stats["failed"] += 1
                if failures >= FAILURES_BEFORE_GIVING_UP:
                    break
                continue
            failures = 0
            self.db.save_artist_map(c["norm"], c["name"], dz_id, conf, how, active=False, image_url=image)
            stats["art_mapped"] = stats.get("art_mapped", 0) + 1
        due = self.db.art_artists_to_poll(ART_POLL_BATCH + 1, self.cat.open_now())
        failures = 0
        for a in due[:ART_POLL_BATCH]:
            try:
                albums = self.cat.artist_albums(a["id"])
            except NotThere:
                failures = 0
                self.db.mark_checked(a["id"], a["name"])
                continue
            except CatalogError as exc:
                failures += 1
                self.last_error = str(exc)
                stats["failed"] += 1
                if failures >= FAILURES_BEFORE_GIVING_UP:
                    break
                continue
            failures = 0
            self.db.save_albums(a["id"], a["name"], albums)
            self.db.mark_checked(a["id"], a["name"])
            stats["art_polled"] = stats.get("art_polled", 0) + 1
        if len(need) > ART_MAP_BATCH or len(due) > ART_POLL_BATCH:
            self.more_to_do = True

    def run_to_completion(self, max_passes: int = 80) -> None:
        """Check now: a forced first pass, then more passes until everything has been looked at (or Deezer says no)."""
        for i in range(max_passes):
            out = self.refresh(force=(i == 0))
            if not out.get("ok") or not self.more_to_do or self._stop.is_set():
                return

    def _read_photos(self, stats: dict) -> None:
        """Photos for artists matched before photos were kept (the library browser shows them). One small call each."""
        if self.cat.open_now():
            return self._read_spotify_photos(stats)
        failures = 0
        for a in self.db.artists_missing_image(PHOTO_BATCH):
            try:
                image = self.cat.artist_info(a["dz_artist_id"]).get("image_url") or ""
            except NotThere:
                image = ""
            except CatalogError as exc:
                failures += 1
                self.last_error = str(exc)
                stats["failed"] += 1
                if failures >= FAILURES_BEFORE_GIVING_UP:
                    return
                continue
            failures = 0
            self.db.set_artist_image(a["dz_artist_id"], image or "-")        # "-": looked, none, so not asked again
            stats["photos"] = stats.get("photos", 0) + 1

    def _read_spotify_photos(self, stats: dict) -> None:
        """The open catalogue has no artist photos: Spotify's search does, when it is connected. Best effort."""
        from .spotify import SpotifyClient, SpotifyError
        todo = self.db.artists_missing_image(PHOTO_BATCH, no_deezer=True)
        client = SpotifyClient(self.config, self.db) if todo else None
        if client is None or not client.is_connected():
            return
        for a in todo:
            try:
                hits = client.search_artists(a["name"], limit=5)
            except SpotifyError as exc:
                log.info("Artist photos not read from Spotify: %s", exc)
                return
            image = next((h.get("image_url") for h in hits if normalize_artist(h.get("name")) == a["norm_name"]), "")
            self.db.set_artist_image(a["dz_artist_id"], image or "-")
            stats["photos"] = stats.get("photos", 0) + 1

    def _read_related(self, stats: dict, force: bool) -> None:
        ids = list(dict.fromkeys(s["dz_id"] for uid in self._people() for s in seeds(self.db, user_id=uid) if self.cat.usable(s["dz_id"])))
        due = self.db.related_due(ids, _stamp(0) if force else _stamp(RELATED_DAYS))
        self.more_to_do = self.more_to_do or len(due) > RELATED_BATCH
        failures = 0
        for dz_id in due[:RELATED_BATCH]:
            try:
                related = self.cat.artist_related(dz_id)
            except NotThere:
                related = []
            except CatalogError as exc:
                failures += 1
                self.last_error = str(exc)
                stats["failed"] += 1
                if failures >= FAILURES_BEFORE_GIVING_UP:
                    return
                continue
            failures = 0
            self.db.save_related(dz_id, related)
            stats["related"] += 1

    def _people(self) -> list[int]:
        """Whose taste is read: the installation's (0) and every account with a source of its own."""
        return [0, *sorted({r["user_id"] for r in self.db.list_user_subsonic()} | set(self._listenbrainz_names()))]

    def _listenbrainz_names(self) -> dict:
        names = {u["id"]: clean_user(u.get("prefs", {}).get("listenbrainz_user")) for u in self.db.list_users()}
        return {uid: name for uid, name in names.items() if name}

    def _logins(self):
        """(account id, server url, credentials) of every music server login; 0 is the installation's own."""
        cfg = self.config
        if cfg.get("library_index") == "opensubsonic" and cfg.get("library_url"):
            yield 0, cfg["library_url"], {"user": cfg.get("library_user", ""), "password": cfg.get("library_pass", ""),
                                          "api_key": cfg.get("library_api_key", "")}
        fallback = default_subsonic_url(cfg)
        for login in self.db.list_user_subsonic():
            url = login["url"] or fallback
            if url:
                yield login["user_id"], url, {"user": login["username"], "password": login["password"]}

    def _read_stars(self) -> None:
        """Likes weighed per artist (taste.from_likes), one call per login. A failure keeps that login's last ones."""
        for user_id, url, auth in self._logins():
            self._stars_of(user_id, url, **auth)

    def _read_plays(self) -> None:
        """What each account played lately: its ListenBrainz listens, else its music server's album play counts. A
        failure keeps the last read; an account with neither source any more is forgotten."""
        self.db.keep_taste_of(self._people())
        now, done = datetime.now(timezone.utc), set()
        since = int((now - timedelta(days=PLAY_DAYS)).timestamp())
        for user_id, name in self._listenbrainz_names().items():
            rows, before = [], int(now.timestamp()) + 60
            try:
                for _ in range(LISTEN_PAGES):
                    page = self.lb.listens(name, before)
                    rows += [r for r in page if r["listened_at"] >= since]
                    if not page or page[-1]["listened_at"] < since:
                        break
                    before = page[-1]["listened_at"]
            except ListenBrainzError as exc:
                log.warning("Could not read recent listens for account %s: %s", user_id, exc)
                done.add(user_id)
                continue
            if rows:
                self.db.replace_artist_plays(user_id, taste.from_listens(rows, now), "listenbrainz")
                done.add(user_id)
        for user_id, url, auth in self._logins():
            if user_id in done:
                continue
            try:
                albums = [a for kind in ("recent", "frequent") for a in
                          (call(url, "getAlbumList2", {"type": kind, "size": 100}, **auth).get("albumList2") or {}).get("album") or []]
            except SubsonicError as exc:
                log.warning("Could not read album plays%s: %s", f" for account {user_id}" if user_id else "", exc)
                continue
            self.db.replace_artist_plays(user_id, taste.from_albums(albums, now), "server")

    def _map_played(self, retry_before: str, stats: dict) -> None:
        """Match the artists people play most but that are not in the library, so they can seed suggestions too."""
        failures, asked = 0, 0
        for uid in self._people():
            for norm, a in list(self.db.artist_plays(uid).items())[:PLAYED_MAPPED]:
                cand = {"norm": norm, "name": a["name"], "isrcs": []}
                if asked >= MAP_BATCH or failures >= FAILURES_BEFORE_GIVING_UP:
                    self.more_to_do = True
                    return
                if not self._needs_mapping(cand, retry_before):
                    continue
                asked += 1
                try:
                    dz_id, conf, how, image = self.map_artist(cand)
                except CatalogError as exc:
                    failures += 1
                    self.last_error = str(exc)
                    stats["failed"] += 1
                    continue
                failures = 0
                self.db.save_artist_map(norm, a["name"], dz_id, conf, how, active=False, image_url=image)

    def _read_songs(self, stats: dict, force: bool) -> None:
        """Pick songs to try for each person, once a day: ListenBrainz's recommendations (matched on Deezer exactly or
        left out) alternating with Deezer's mixes around the artists they play and like most."""
        for uid in self._people():
            hours = SONGS_HOURS if len(self.db.song_suggestions(uid)) >= SONGS_ENOUGH else 1      # still learning: sooner
            if not force and time.time() - self.db.songs_read_at(uid) < hours * 3600:
                continue
            try:
                songs = self._pick_songs(uid)
            except CatalogError as exc:
                self.last_error = str(exc)
                stats["failed"] += 1
                return
            self.db.save_song_suggestions(uid, songs)
            stats["songs"] = stats.get("songs", 0) + len(songs)

    def _pick_songs(self, uid: int) -> list[dict]:
        own = self.db.library_song_keys()
        picked, mixes = [], []
        name = self._listenbrainz_names().get(uid) if self.config.get("suggest_plays", True) else None
        if name:
            try:
                for want in self.lb.recommended(name, limit=SONGS_LOOKED_UP):
                    if (normalize_artist(want["artist"]), normalize_title(want["title"])) in own:
                        continue
                    hit = self.cat.find_song(want)
                    if hit:
                        picked.append({**hit, "source": "listenbrainz", "because": ""})
            except ListenBrainzError as exc:
                log.warning("Could not read recommendations for account %s: %s", uid, exc)
        failed, asked = None, [s for s in seeds(self.db, user_id=uid) if self.cat.usable(s["dz_id"])][:MIX_SEEDS]
        for s in asked:
            try:
                others = [t for t in self.cat.artist_radio(s["dz_id"]) if t["artist_id"] != s["dz_id"]]
            except CatalogError as exc:                   # one artist without a mix does not cost the others theirs
                failed = exc
                continue
            mixes += [(s["weight"] / (1 + i / 4), {**t, "source": s["why"], "because": s["name"]}) for i, t in enumerate(others)]
        if failed and not (mixes or picked):
            raise failed
        mixes = [t for _, t in sorted(mixes, key=lambda x: -x[0])]
        gone = {(normalize_artist(t["artist"]), normalize_title(t["title"])) for t in self.db.dismissed_songs(uid)}
        out, seen, per_artist = [], set(own) | gone, Counter()
        for t in (t for pair in zip_longest(picked, mixes) for t in pair if t):
            key = (normalize_artist(t["artist"]), normalize_title(t["title"]))
            if key in seen or per_artist[key[0]] >= SONGS_PER_ARTIST:
                continue
            seen.add(key)
            per_artist[key[0]] += 1
            out.append(t)
            if len(out) >= SONGS_KEPT:
                break
        return out

    def _stars_of(self, user_id: int, url: str, **auth) -> None:
        try:
            inner = call(url, "getStarred2", {}, **auth)
        except SubsonicError as exc:
            log.warning("Could not read starred songs%s: %s", f" for account {user_id}" if user_id else "", exc)
            return
        self.db.replace_artist_taste(taste.from_likes(inner.get("starred2") or {}, datetime.now(timezone.utc)), user_id)

    def _needs_mapping(self, cand: dict, retry_before: str) -> bool:
        row = self.db.get_artist_map(cand["norm"])
        if row is None or row["source"] == "pending":
            return True
        return row["dz_artist_id"] is None and (row["mapped_at"] or "") < retry_before

    def status(self) -> dict:
        return {**self.db.artist_map_counts(), "last_run": self.last_run, "last_checked": self.db.last_release_check(),
                "last_error": self.last_error, "more_to_do": self.more_to_do}

    # ── the thread ────────────────────────────────────────────────────────────
    def request(self) -> None:
        self._wake.set()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="releases")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(5)

    def _run(self) -> None:
        if self._stop.wait(90):                                    # let the library index load first
            return
        due = 0.0
        while not self._stop.is_set():
            # Whether or not New releases is on: is Deezer still there, and are its ids known elsewhere too?
            try:
                self.cat.tick()
            except Exception:                                      # a locked database must not end this thread
                log.exception("the catalogue check failed")
            moving = self.bridge.step()
            if self.config.get("releases_enabled") and (time.monotonic() >= due or self._wake.is_set()):
                self._wake.clear()
                self.refresh()
                due = time.monotonic() + (600 if self.more_to_do else self.refresh_hours * 3600)
            self._wake.wait(MOVING_SECONDS if moving else IDLE_SECONDS)
            if not self.config.get("releases_enabled"):
                self._wake.clear()
