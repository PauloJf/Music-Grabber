"""The operations layer: everything the API and the CLI can do, as plain methods.

``Ops`` works on a ``GrabberService`` and returns JSON-able dicts/lists. The Flask API
(api/) and the CLI (cli.py) are thin shells over it, so both behave identically. Failures
are ``OpsError`` with a stable ``code`` (the API maps it to an HTTP status).
"""

import hmac
import logging
import os
import random
import re
import secrets
import threading
import time
from collections import Counter, OrderedDict
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from html import unescape
from typing import Optional
from urllib.parse import urlsplit

from . import accounts, library_browse, library_covers, lrclib, suggest, tagger_link, totp
from .catalog import MODES as CATALOG_MODES, Catalog, CatalogError, is_deezer, valid_id
from .config import SECRET_KEYS, __version__, masked, save_settings, settings_file_path
from .db import GRAB_TERMINAL
from .deezer_catalog import health as deezer_health
from .library_covers import CoverCache
from .listenbrainz import ListenBrainzError, clean_user
from .notify import Notifier
from .enqueue import enqueue_track
from .matching import library_match, other_song, two_places
from .preview_clips import ClipCache, ClipError
from .providers.ytdlp import YtDlpProvider
from .path_template import render
from .text import normalize_artist, normalize_title, title_key
from .spotify import SpotifyAuthError, SpotifyError, parse_playlist_id
from .subsonic import SubsonicError, call as subsonic_call
from .transcode import PROFILES
from .urls import server_key
from .wiring import build_player, default_subsonic_url

log = logging.getLogger(__name__)

PROVIDER_NAMES = ("deezer", "ytdlp")
DEEZER_QUALITIES = ("MP3_128", "MP3_320", "FLAC")
MASK = "********"
OAUTH_STATE_TTL = 600
SESSION_DAYS = 14
# Integration API keys: what a key may do (docs/plans/integration-and-suggestions.md).
ISRC = re.compile(r"[A-Z]{2}[A-Z0-9]{3}\d{7}")
API_SCOPES = ("browse", "request", "library", "suggestions", "stats")
KEY_PREFIX = "mgk_"
# Per-user preferences: key -> (kind, allowed values or range).
PREFS = {"theme": ("enum", ("system", "light", "dark")), "preview_volume": ("float", (0.0, 1.0)),
         "listenbrainz_user": ("lbuser", None)}


class OpsError(Exception):
    """A request that cannot be done. ``code`` is stable; ``http`` is the status the API uses."""

    def __init__(self, code: str, message: str = "", http: int = 400, **extra):
        super().__init__(message or code)
        self.code, self.http, self.extra = code, http, extra

    def to_dict(self) -> dict:
        return {"error": self.code, "message": str(self), **self.extra}


def _not_found(what="item") -> OpsError:
    return OpsError("not_found", f"{what} not found", 404)


def _plain(html_text) -> str:
    """A biography or album notes as plain text: links (Last.fm's "Read more") and tags dropped, entities decoded."""
    text = re.sub(r"<a\b[^>]*>.*?</a>", "", str(html_text or "")[:10_000], flags=re.S | re.I)
    text = unescape(re.sub(r"<[^>]+>", "", text))
    return re.sub(r"[ \t]+", " ", text).strip()


# Settings that can be changed at runtime. kind: str | bool | int | float | secret | enum.
SETTINGS = {
    "output_format":         ("enum", tuple(PROFILES)),
    "path_template":         ("str", None),
    "provider_order":        ("str", None),
    "deezer_quality":        ("enum", DEEZER_QUALITIES),
    "deezer_arl":            ("secret", None),
    "spotify_client_id":     ("str", None),
    "spotify_client_secret": ("secret", None),
    "auto_accept_threshold": ("float", (0.0, 1.0)),
    "ask_threshold":         ("float", (0.0, 1.0)),
    "grab_dry_run":          ("bool", None),
    "lyrics_enabled":        ("bool", None),
    "write_spotify_id_tag":  ("bool", None),
    "fill_metadata":         ("bool", None),
    "spotify_sync_minutes":  ("int", (1, 24 * 60)),
    "grab_workers":          ("int", (1, 3)),
    "ntfy_url":              ("str", None),
    "ntfy_topic":            ("secret", None),
    "ntfy_notify_done":      ("bool", None),
    "ui_public_url":         ("str", None),
    "catalog":               ("enum", CATALOG_MODES),
    "releases_enabled":      ("bool", None),
    "releases_notify":       ("bool", None),
    "suggest_gaps":          ("bool", None),
    "suggest_artists":       ("bool", None),
    "suggest_songs":         ("bool", None),
    "suggest_stars":         ("bool", None),
    "suggest_plays":         ("bool", None),
    "bpm_tagger_url":        ("str", None),
    "bpm_tagger_api_key":    ("secret", None),
}
# Cleared in Settings, these go back to what the environment says (the env is the default; Settings overrides it).
ENV_DEFAULTS = {"deezer_arl": "DEEZER_ARL", "spotify_client_id": "SPOTIFY_CLIENT_ID",
                "spotify_client_secret": "SPOTIFY_CLIENT_SECRET", "bpm_tagger_url": "BPM_TAGGER_URL",
                "bpm_tagger_api_key": "BPM_TAGGER_API_KEY"}
# Needs a restart to take effect (threads and wiring are created at boot).
RESTART_KEYS = {"grab_workers", "spotify_sync_minutes"}


def _coerce(key: str, value, kind: str, arg):
    if kind == "bool":
        if isinstance(value, bool):
            return value
        if str(value).strip().lower() in ("1", "true", "yes", "on"):
            return True
        if str(value).strip().lower() in ("0", "false", "no", "off"):
            return False
        raise OpsError("invalid_setting", f"{key} must be true or false")
    if kind in ("int", "float"):
        try:
            v = int(value) if kind == "int" else float(value)
        except (TypeError, ValueError):
            raise OpsError("invalid_setting", f"{key} must be a number") from None
        lo, hi = arg
        if not lo <= v <= hi:
            raise OpsError("invalid_setting", f"{key} must be between {lo} and {hi}")
        return v
    value = "" if value is None else str(value).strip()
    if kind == "enum" and value not in arg:
        raise OpsError("invalid_setting", f"{key} must be one of: {', '.join(arg)}")
    if key == "provider_order":
        names = [p.strip().lower() for p in value.split(",") if p.strip()]
        bad = [n for n in names if n not in PROVIDER_NAMES]
        if bad or not names:
            raise OpsError("invalid_setting", f"provider_order must list {', '.join(PROVIDER_NAMES)} "
                           f"(got {value or 'nothing'})")
        return ",".join(names)
    if key in ("ntfy_url", "ui_public_url", "bpm_tagger_url") and value:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise OpsError("invalid_setting", f"{key} must be an http:// or https:// URL")
        if parts.username or parts.password:
            raise OpsError("invalid_setting", f"{key} must not contain credentials")
    if key == "path_template":
        if not value:
            raise OpsError("invalid_setting", "path_template cannot be empty")
        try:
            sample = render(value, {"title": "T", "artist": "A", "album": "L", "track_no": 1}, "mp3")
        except Exception as exc:
            raise OpsError("invalid_setting", f"path_template does not render: {exc}") from None
        if not sample.endswith(".mp3"):
            raise OpsError("invalid_setting", "path_template must end with {ext}")
    return value


# A search compares its results with the whole queue: the same titles, over and over.
_norm_title = lru_cache(maxsize=8192)(title_key)
_norm_artist = lru_cache(maxsize=8192)(normalize_artist)


class Ops:
    def __init__(self, service, config: dict, settings_path: Optional[str] = None):
        self.svc = service
        self.db = service.db
        self.config = config
        self.settings_path = settings_path or settings_file_path(config["db_path"])
        self._started = time.time()
        self._oauth_states: dict[str, float] = {}
        self._clips: Optional[ClipCache] = None
        self.covers = CoverCache(config.get("library_dir") or config.get("music_dir") or "",
                                 os.path.join(os.path.dirname(os.path.abspath(config["db_path"])), "covers"))
        self._wrapped = None                             # WrappedService, made on first use
        self._weekly = None                              # Weeks, over the same service
        self._media: dict = {}                           # (ListenBrainz user, year) -> (when, Deezer previews/photos)
        self.cat = Catalog(config, self.db)
        self._totals: dict[str, int] = {}                # catalogue album id -> track count, for "3 of 12 in library"
        self._player = None                              # SubsonicPlayer, made on first use (False: not configured)
        self._players: dict = {}                         # user id -> (their login, their SubsonicPlayer)
        self._matcher: Optional[tuple] = None            # (library view, SongIndex over it)
        self._lyrics: OrderedDict = OrderedDict()        # library path -> lyrics (or None), the last few looked up
        self._lock = threading.Lock()

    # ── status ────────────────────────────────────────────────────────────────
    def status(self, user_id: int = 0) -> dict:
        db = self.db
        playlists = db.list_playlists()
        pipe = self.svc.pool.pipeline
        sync = self.svc.sync
        return {
            "version": __version__,
            "uptime_seconds": int(time.time() - self._started),
            "spotify": self.svc.status(),
            "library": {"index": self.svc.index.source.name if self.svc.index.source else None,
                        "tracks": db.library_count(),
                        "auto_queue_paused": sync.queue_paused()},
            "analysis": getattr(self.svc, "analysis", pipe.analysis).name,
            "mirror": {"enabled": self._mirror is not None, "disabled": bool(self._mirror and self._mirror.disabled)},
            "hooks": getattr(getattr(self.svc, "hooks", None), "names", []),
            "providers": [p.name for p in pipe.providers],
            "queue": db.get_queue_counts(),
            "grabbed_total": db.get_grabbed_total(),
            "managed_files": db.get_grabbed_count(),
            "last_synced_epoch": max(sync.last_synced_epoch, db.get_last_sync()) or None,
            "playlists": {
                "total": len(playlists),
                "watched": sum(1 for p in playlists if p.get("enabled")),
                "have": sum(p.get("have_count", 0) for p in playlists),
                "missing": sum(p.get("missing_count", 0) for p in playlists),
                "queued": sum(p.get("queued_count", 0) for p in playlists),
            },
            "dry_run": bool(self.config.get("grab_dry_run")),
            "releases_enabled": bool(self.config.get("releases_enabled")),
            "catalog": self.cat.status(),
            "player": self.player_info(user_id),
        }

    def stats_summary(self) -> dict:
        """The dashboard feed: counts and recency only, nothing per user (``GET /api/v1/stats``)."""
        from . import stats
        return stats.summary(self.db, self.config)

    # ── playlists ─────────────────────────────────────────────────────────────
    def playlists_list(self) -> dict:
        playlists = self.db.list_playlists()
        mirror = self._mirror_info(playlists)
        for p in playlists:
            p["mirror"] = mirror.get(p["id"])
        return {"playlists": playlists}

    # ── Navidrome playlist mirror (Q5) ────────────────────────────────────────
    @property
    def _mirror(self):
        return getattr(self.svc, "mirror", None)

    def _mirror_info(self, playlists=None) -> dict:
        """Per playlist: {enabled, state, name, matched, unresolved, synced_at, note, error}, or
        nothing at all when the mirror is not configured."""
        if self._mirror is None:
            return {}
        states = self.db.list_mirrors()
        out = {}
        for p in playlists if playlists is not None else self.db.list_playlists():
            st = states.get(p["id"]) or {}
            on = bool(p.get("mirror", 1)) and bool(p.get("enabled"))
            out[p["id"]] = {"enabled": on, "state": st.get("state") or ("pending" if on else "off"),
                            "name": st.get("remote_name"), "matched": st.get("matched") or 0,
                            "unresolved": st.get("unresolved") or 0, "synced_at": st.get("synced_at"),
                            "note": st.get("note") or "", "error": st.get("last_error") or ""}
        return out

    def mirror_status(self) -> dict:
        m = self._mirror
        return {"enabled": m is not None, "target": "navidrome" if m else None,
                "disabled": bool(m and m.disabled), "prefix": m.prefix if m else None,
                "playlists": self._mirror_info()}

    def mirror_run(self, pid=None) -> dict:
        """Mirror now: one playlist, or every enabled one. Runs in the calling thread."""
        m = self._mirror
        if m is None:
            raise OpsError("mirror_disabled", "the playlist mirror is off: set PLAYLIST_MIRROR=navidrome", 409)
        if pid is not None:
            self._playlist(pid)
        try:
            m.run_pass(only=int(pid) if pid is not None else None, retry_unresolved=True)
        except SubsonicError as exc:
            raise OpsError("navidrome_error", str(exc), 502) from None
        return {"ok": True, **self.mirror_status()}

    def playlist_mirror(self, pid: int, action: str = "now") -> dict:
        """now | on | off | reset | remove for one playlist (see music_grabber/mirror.py)."""
        self._playlist(pid)
        pid = int(pid)
        if action in ("on", "off"):
            self.db.set_playlist_mirror(pid, action == "on")
            return {"ok": True, "enabled": action == "on"}
        m = self._mirror
        if action not in ("now", "reset", "remove"):
            raise OpsError("invalid_action", "action must be now, on, off, reset or remove")
        if m is None:
            raise OpsError("mirror_disabled", "the playlist mirror is off: set PLAYLIST_MIRROR=navidrome", 409)
        try:
            if action == "remove":
                return {"ok": True, "removed": m.remove(pid)}
            if action == "reset":
                m.reset(pid)
            return self.mirror_run(pid)
        except SubsonicError as exc:
            raise OpsError("navidrome_error", str(exc), 502) from None

    def _playlist(self, pid: int) -> dict:
        p = self.db.get_playlist(int(pid), with_counts=True)
        if not p:
            raise _not_found("playlist")
        return p

    def playlist_get(self, pid: int, status: str = "") -> dict:
        p = self._playlist(pid)
        return {"playlist": p, "tracks": self.db.get_playlist_tracks(p["id"], status)}

    def playlist_add(self, value: str) -> dict:
        sid = parse_playlist_id(value)
        if not sid:
            raise OpsError("invalid_playlist", "give a Spotify playlist URL, URI or id")
        name, image, count = sid, "", 0
        client = self.svc.client
        if client.is_connected():
            try:
                meta = client.get_playlist_meta(sid)
                name, image, count = meta["name"] or sid, meta["image_url"], meta["track_count"]
            except SpotifyAuthError as exc:
                raise OpsError("spotify_auth", str(exc), 401) from None
            except SpotifyError as exc:
                raise OpsError("spotify_error", str(exc), 502) from None
        pid = self.db.add_playlist(sid, name, image, count)
        self.svc.request_sync()
        return {"ok": True, "playlist": self._playlist(pid), "connected": client.is_connected()}

    def playlist_remove(self, pid: int) -> dict:
        self._playlist(pid)
        self.db.delete_playlist(int(pid))
        return {"ok": True}

    def playlist_enable(self, pid: int, enabled: bool = True) -> dict:
        self._playlist(pid)
        self.db.set_playlist_enabled(int(pid), bool(enabled))
        return {"ok": True, "enabled": bool(enabled)}

    def sync(self, pid: Optional[int] = None) -> dict:
        """Sync one playlist now, or every enabled one. Runs in the calling thread."""
        client = self.svc.client
        if not client.is_connected():
            raise OpsError("spotify_disconnected", "Spotify is not connected: run `spotify-login`", 409)
        try:
            if pid is not None:
                self._playlist(pid)
                started = self.svc.sync.sync_playlist(int(pid), wait=False) is not None
            else:
                started = self.svc.sync.sync_all(wait=False)
        except SpotifyAuthError as exc:
            raise OpsError("spotify_auth", str(exc), 401) from None
        except SpotifyError as exc:
            raise OpsError("spotify_error", str(exc), 502) from None
        if not started:
            raise OpsError("already_syncing", "a sync is already running; wait for it to finish", 409)
        return {"ok": True, "error": "" if pid is not None else self.svc.sync.last_error,
                **self.playlists_list(), "queue": self.db.get_queue_counts()}

    def enqueue_missing(self, pid: int) -> dict:
        self._playlist(pid)
        return {"ok": True, "enqueued": self.svc.enqueue_missing(int(pid))}

    # ── queue ─────────────────────────────────────────────────────────────────
    def queue_list(self, status: str = "") -> dict:
        return {"items": self.db.get_queue(status), "counts": self.db.get_queue_counts()}

    def queue_history(self) -> dict:
        return {"items": self.db.get_grab_history()}

    def _item(self, item_id: int) -> dict:
        item = self.db.get_grab_item(int(item_id))
        if not item:
            raise _not_found("queue item")
        return item

    def queue_item(self, item_id: int) -> dict:
        item = self._item(item_id)
        return {"item": item, "candidates": self.db.get_grab_candidates(item["id"]),
                "events": self.db.get_grab_events(item["id"])}

    def queue_add(self, meta: dict) -> dict:
        """Manually enqueue a track (from a Spotify search, or by hand)."""
        if not (meta.get("title") or meta.get("spotify_track_id") or meta.get("isrc")):
            raise OpsError("invalid_track", "a title, a Spotify track id or an ISRC is required")
        keys = ("spotify_track_id", "title", "artist", "album", "album_artist", "duration_ms",
                "isrc", "track_no", "disc_no", "year", "cover_url")
        item_id = self.db.enqueue_grab({k: meta.get(k) for k in keys})
        if item_id is None:
            raise OpsError("already_queued", "already queued", 409)
        self.svc.request_sync()
        return {"ok": True, "id": item_id}

    def queue_retry(self, item_id: int) -> dict:
        item = self._item(item_id)
        if item["status"] not in ("failed", "skipped"):
            raise OpsError("not_retryable", f"item is {item['status']}", status=item["status"])
        self._not_stopping(item)
        self.db.update_grab(item["id"], error=None, progress=0)
        self.db.transition(item["id"], "pending", "retry")
        return {"ok": True}

    def _not_stopping(self, item: dict) -> None:
        if item["id"] in self.svc.pool.pipeline.busy:
            raise OpsError("still_stopping", "it is still stopping; try again in a moment", 409)

    def queue_rematch(self, item_id: int) -> dict:
        """Choose another version of something finished, failed or skipped: it goes to the Inbox with the candidates of
        its last search. A file already filed stays where it is."""
        item = self._item(item_id)
        if item["status"] not in GRAB_TERMINAL:
            raise OpsError("not_rematchable", f"item is {item['status']}", 409, status=item["status"])
        self._not_stopping(item)
        if self.db.find_inflight(item):
            raise OpsError("already_queued", "this song is already in the queue again", 409)
        kept = f" (already filed: {os.path.basename(item['final_path'])})" if item.get("final_path") else ""
        self.db.update_grab(item["id"], error=None, progress=0, chosen_candidate_id=None, search_override=None)
        self.db.transition(item["id"], "awaiting_user", f"choose another version{kept}")
        return {"ok": True, "id": item["id"]}

    def queue_cancel_waiting(self) -> dict:
        """Cancel everything that has not started."""
        return {"ok": True, "cancelled": self.db.cancel_pending()}

    def queue_retry_failed(self) -> dict:
        return {"ok": True, "requeued": self.db.requeue_grabs("failed", "retry (all failed)", error=None, progress=0)}

    def queue_cancel(self, item_id: int) -> dict:
        item = self._item(item_id)
        if item["status"] in GRAB_TERMINAL:
            raise OpsError("already_terminal", f"item is {item['status']}", status=item["status"])
        self.db.transition(item["id"], "skipped", "cancelled")
        return {"ok": True}

    def queue_delete(self, item_id: int) -> dict:
        item = self._item(item_id)
        if item["status"] not in GRAB_TERMINAL:
            raise OpsError("not_deletable", f"cancel it first (item is {item['status']})",
                           status=item["status"])
        self.db.delete_grab(item["id"])
        return {"ok": True}

    def queue_clear_completed(self) -> dict:
        return {"ok": True, "removed": self.db.delete_completed_grabs()}

    def queue_priority(self, item_id: int, priority: int) -> dict:
        """``priority`` is a number (higher goes first), or "front": ahead of everything that waits."""
        self._item(item_id)
        try:
            pri = self.db.top_priority() + 1 if priority == "front" else int(priority)
        except (TypeError, ValueError):
            raise OpsError("invalid_priority", "priority must be an integer") from None
        self.db.update_grab(int(item_id), priority=pri)
        return {"ok": True, "priority": pri}

    # ── inbox (ambiguous matches waiting for a human) ─────────────────────────
    def inbox_list(self) -> dict:
        items = self.db.get_queue("awaiting_user")
        found = self.db.get_grab_candidates_of([it["id"] for it in items])
        for it in items:
            it["candidates"] = found.get(it["id"], [])
        return {"items": items}

    def _awaiting(self, item_id: int) -> dict:
        item = self._item(item_id)
        if item["status"] != "awaiting_user":
            raise OpsError("not_awaiting", f"item is {item['status']}", status=item["status"])
        return item

    def inbox_preview(self, item_id: int, candidate_id=None) -> dict:
        """Something to listen to before choosing: a candidate's 30-second Deezer preview, or (no
        candidate) the track being looked for, found in the catalogue. ``url`` is empty when
        there is none; a YouTube candidate has no preview but ``open_url`` to listen to it there."""
        item = self._item(item_id)
        if candidate_id in (None, ""):
            url = self.cat.original_preview(item)
            return {"url": url, "open_url": "",
                    "reason": "" if url else "no preview found for the original track"}
        cand = self.db.get_grab_candidate(int(candidate_id))
        if not cand or cand["queue_item_id"] != item["id"]:
            raise OpsError("invalid_candidate", "that candidate does not belong to this item")
        if cand["provider"] == "deezer":
            url = (self.cat.original_preview(cand) if self.cat.open_now()
                   else self.cat.track_preview_url(cand["provider_track_id"] or ""))
            return {"url": url, "open_url": "", "reason": "" if url else "no preview found for this track"}
        link = cand.get("url") or (f"https://music.youtube.com/watch?v={cand['provider_track_id']}"
                                   if cand["provider"] == "ytdlp" and cand.get("provider_track_id") else "")
        link = link if link.startswith("https://") else ""
        if cand["provider"] == "ytdlp":
            # A 30-second clip cut on the server; when that fails the caller still gets the link to open.
            try:
                name = self.preview_clips().clip_for(cand)
            except ClipError as exc:
                return {"url": "", "clip": "", "open_url": link,
                        "reason": f"couldn't make a preview ({exc}); open it to listen"}
            return {"url": "", "clip": name, "open_url": link, "reason": ""}
        return {"url": "", "open_url": link, "reason": "this source has no preview; open it to listen"}

    def preview_clips(self) -> ClipCache:
        """The cache of YouTube preview clips (under the data folder), made on first use."""
        if self._clips is None:
            def ydl_cls():
                prov = next((p for p in self.svc.pool.pipeline.providers if getattr(p, "name", "") == "ytdlp"), None)
                return (prov or YtDlpProvider(self.config))._YoutubeDL()
            self._clips = ClipCache(os.path.join(os.path.dirname(os.path.abspath(self.config["db_path"])), "previews"), ydl_cls)
        return self._clips

    def inbox_choose(self, item_id: int, candidate_id: int) -> dict:
        item = self._awaiting(item_id)
        cand = self.db.get_grab_candidate(int(candidate_id)) if candidate_id else None
        if not cand or cand["queue_item_id"] != item["id"]:
            raise OpsError("invalid_candidate", "that candidate does not belong to this item")
        self.db.update_grab(item["id"], chosen_candidate_id=cand["id"], search_override=None)
        self.db.transition(item["id"], "pending", f"chose candidate #{cand['id']}")
        return {"ok": True}

    def inbox_search(self, item_id: int, query: str) -> dict:
        item = self._awaiting(item_id)
        query = str(query or "").strip()
        if not query:
            raise OpsError("query_required", "give a search query")
        self.db.update_grab(item["id"], search_override=query, chosen_candidate_id=None)
        self.db.transition(item["id"], "pending", f"re-search: {query}")
        return {"ok": True}

    def inbox_research(self, item_id: int) -> dict:
        item = self._awaiting(item_id)
        self.db.update_grab(item["id"], search_override=None, chosen_candidate_id=None)
        self.db.transition(item["id"], "pending", "search again (original metadata)")
        return {"ok": True}

    def inbox_research_all(self) -> dict:
        return {"ok": True, "requeued": self.db.requeue_grabs("awaiting_user", "search again (all)",
                                                              search_override=None, chosen_candidate_id=None)}

    def inbox_skip(self, item_id: int) -> dict:
        item = self._awaiting(item_id)
        filed = bool(item.get("final_path")) and os.path.isfile(item["final_path"])      # sent back by queue_rematch
        self.db.transition(item["id"], *(("done", "kept the filed version") if filed else ("skipped", "skipped from inbox")))
        return {"ok": True, "kept": filed}

    # ── library ───────────────────────────────────────────────────────────────
    def library_refresh(self) -> dict:
        try:
            return {"ok": True, **self.svc.index.refresh()}
        except Exception as exc:
            raise OpsError("library_error", str(exc), 502) from None

    @staticmethod
    def _paging(limit, offset, least: int = 1) -> tuple[int, int]:
        try:
            return max(least, min(int(limit), 500)), max(0, int(offset))
        except (TypeError, ValueError):
            raise OpsError("invalid_paging", "limit and offset must be numbers", 400) from None

    def library_list(self, query: str = "", limit: int = 100, offset: int = 0) -> dict:
        """The tracks the library index knows (what search marks as owned), a page at a time."""
        limit, offset = self._paging(limit, offset)
        tracks, total = self.db.library_list(str(query or "").strip(), limit, offset)
        return {"tracks": tracks, "total": total, "limit": limit, "offset": offset, "q": str(query or "").strip(),
                "index": self.svc.index.source.name if self.svc.index.source else None}

    # ── browsing the library by artist / album ────────────────────────────────
    def _with_art(self, albums: list[dict]) -> list[dict]:
        """Cover and Deezer ids for album summaries, from what New releases already cached (no Deezer calls)."""
        art, by_dz = self.db.artist_art(), self.db.album_art_all()
        for a in albums:
            info = art.get(normalize_artist(a["artist"]))
            a.update(cover_url="", dz_album_id=None, dz_artist_id=info["dz_id"] if info else None)
            if info:
                nt = title_key(a["title"])
                same = [x for x in by_dz.get(info["dz_id"], []) if suggest.same_album(x[0], nt)]
                if same:                                     # the album itself before another edition of it
                    _, a["cover_url"], a["dz_album_id"] = min(same, key=lambda x: x[0] != nt)
        return albums

    def library_artists(self, query: str = "") -> dict:
        art = self.db.artist_art()
        out = library_browse.artists(self.db.library_view(), str(query or ""))
        for a in out:
            info = art.get(normalize_artist(a["name"]))
            a["image_url"] = (info["image_url"] if info and info["image_url"] != "-" else "")
        return {"artists": out, "total": len(out)}

    def library_artist(self, name: str) -> dict:
        page = library_browse.artist_page(self.db.library_view(), str(name or ""))
        if not page:
            raise _not_found("artist")
        info = self.db.artist_art().get(normalize_artist(page["name"]))
        page["dz_artist_id"] = info["dz_id"] if info else None
        page["image_url"] = info["image_url"] if info and info["image_url"] != "-" else ""
        self._with_art(page["albums"])
        self._with_art(page["appears_on"])
        return page

    def library_albums(self, query: str = "", limit=0, offset=0, sort: str = "title") -> dict:
        """The library's albums; ``limit`` 0 (the default) means all of them, else a page of at most 500."""
        if sort not in library_browse.ALBUM_SORTS:
            raise OpsError("invalid_sort", f"sort must be one of {', '.join(library_browse.ALBUM_SORTS)}", 400)
        limit, offset = self._paging(limit, offset, least=0)
        found = library_browse.albums(self.db.library_view(), str(query or ""), sort)
        page = found[offset:offset + limit] if limit else found[offset:]
        return {"albums": self._with_art(page), "total": len(found), "limit": limit, "offset": offset, "sort": sort}

    def library_album(self, artist: str, album: str) -> dict:
        page = library_browse.album_page(self.db.library_view(), str(artist or ""), str(album or ""))
        if not page:
            raise _not_found("album")
        self._with_art([page])
        return page

    def library_album_catalogue(self, artist: str, album: str) -> dict:
        """The catalogue's page for an album you have, to see and get what is missing: ``dz_album_id`` is None when it
        can't be told for certain. First what New releases cached, then the ISRC of one of its songs, then a search;
        every one of them must name the same album (an ISRC alone often leads to a compilation)."""
        page = self.library_album(artist, album)
        if page["dz_album_id"] or page["title"] == library_browse.NO_ALBUM:
            return {"dz_album_id": page["dz_album_id"]}
        title, owner = title_key(page["title"]), normalize_artist(page["artist"])
        isrc = next((r["isrc"] for r in (self.db.library_track(t["path"]) or {} for t in page["tracks_list"][:3]) if r.get("isrc")), "")
        found = (self.cat.track_detail_by_isrc(isrc) or {}).get("album") or {} if isrc else {}
        if found.get("id") and suggest.same_album(title_key(found.get("title")), title):
            return {"dz_album_id": str(found["id"])}
        hits = [h for h in self._catalog(self.cat.search, "album", f"{page['artist']} {page['title']}", 10)
                if normalize_artist(h.get("artist")) == owner and suggest.same_album(title_key(h.get("title")), title)]
        best = next((h for h in hits if title_key(h.get("title")) == title), hits[0] if hits else None)
        return {"dz_album_id": best["dz_id"] if best else None}

    def library_cover(self, paths: list, fallback: str = "") -> dict:
        """Where an album's cover is: the picture embedded in one of its tracks (a cached thumbnail), else the Deezer cover
        New releases cached, else nothing. Only paths the library index knows are read."""
        for p in paths[:3]:
            if self.db.library_track(str(p)) is None:
                continue
            got = self.covers.thumbnail(str(p))
            if got:
                return {"file": got[0], "mime": got[1]}
        if fallback and library_covers.catalogue_cover(fallback):
            return {"redirect": fallback}
        raise _not_found("cover")

    def library_related(self, path: str) -> dict:
        """Where an owned track lives in the catalogue, and who is related to its artist. The ISRC names the track,
        artist and album exactly; without one only the artist can be found (the artist map the new releases
        keep, then an equal-name search), never a guess. ``found`` is False when nothing is certain."""
        row = self.db.library_track(str(path or ""))
        if not row:
            raise _not_found("track")
        artist = album = track = None
        how = ""
        if row.get("isrc"):
            d = self.cat.track_detail_by_isrc(row["isrc"])
            if d is None:
                raise OpsError(*self._unreachable("the catalogue is unreachable"))
            if d.get("id") and (d.get("artist") or {}).get("id"):
                artist = {"dz_id": str(d["artist"]["id"]), "name": d["artist"].get("name") or ""}
                if (d.get("album") or {}).get("id"):
                    album = {"dz_id": str(d["album"]["id"]), "title": d["album"].get("title") or ""}
                track = {"dz_id": str(d["id"]), "title": d.get("title") or row.get("title") or ""}
                how = "isrc"
        if artist is None and row.get("norm_artist"):
            mapped = self.db.get_artist_map(row["norm_artist"])
            if mapped and mapped.get("dz_artist_id"):
                artist, how = {"dz_id": mapped["dz_artist_id"], "name": mapped.get("name") or row.get("artist") or ""}, "artist_map"
        if artist is None and row.get("artist"):
            hits = [h for h in self._catalog(self.cat.search, "artist", row["artist"], 5)
                    if normalize_artist(h["name"]) == normalize_artist(row["artist"])]
            if hits:
                best = max(hits, key=lambda h: h.get("fans") or 0)
                artist, how = {"dz_id": best["dz_id"], "name": best["name"]}, "name"
        related = []
        if artist:
            related = [{k: a[k] for k in ("dz_id", "name", "image_url", "fans")}
                       for a in self._catalog(self.cat.artist_related, artist["dz_id"])]
        return {"found": artist is not None, "matched_by": how or None, "artist": artist, "album": album,
                "track": track, "related": related}

    def ledger_rebuild(self) -> dict:
        """Add a ledger row for every library file that carries our Spotify id tag and has none.
        Only adds: existing rows and the files themselves are never touched. Needs the
        filesystem library index (the OpenSubsonic API does not expose custom tags)."""
        index = self.svc.index
        if not index.source or index.source.name != "filesystem":
            raise OpsError("unsupported", "ledger rebuild reads tags from files: it needs "
                           "LIBRARY_INDEX=filesystem", 400)
        try:
            index.refresh()
        except Exception as exc:
            raise OpsError("library_error", str(exc), 502) from None
        root = index.root
        tagged = self.db.library_tagged()
        rows = [{"spotify_track_id": t["spotify_track_id"], "isrc": t["isrc"], "rel_path": t["path"],
                 "abs_path": os.path.join(root, *t["path"].split("/")),
                 "output_format": os.path.splitext(t["path"])[1].lstrip(".").lower(),
                 "placed_hash": t["change_token"]} for t in tagged]
        added = self.db.add_grabbed_files_missing(rows)
        return {"ok": True, "tagged_files": len(rows), "added": added, "already_in_ledger": len(rows) - added}

    # ── accounts ──────────────────────────────────────────────────────────────
    def auth_state(self) -> dict:
        return {"needs_setup": self.db.count_users() == 0}

    def _public_user(self, user: dict) -> dict:
        return {k: user.get(k) for k in ("id", "username", "role", "prefs", "created_at", "last_login")}

    def _validated(self, username: str, password: str) -> str:
        username = username.strip() if isinstance(username, str) else ""
        problem = accounts.check_username(username) or accounts.check_password(password, username)
        if problem:
            raise OpsError("invalid_account", problem)
        return username

    def _make_user(self, username: str, password: str, role: str) -> dict:
        username = self._validated(username, password)
        if role not in accounts.ROLES:
            raise OpsError("invalid_account", f"role must be one of: {', '.join(accounts.ROLES)}")
        try:
            return self._public_user(self.db.create_user(username, accounts.hash_password(password), role))
        except ValueError:
            raise OpsError("username_taken", "that username is already taken", 409) from None

    def create_first_admin(self, username: str, password: str) -> dict:
        with self._lock:                       # two simultaneous setups must not both win
            if self.db.count_users():
                raise OpsError("already_set_up", "an account already exists; sign in instead", 409)
            return self._make_user(username, password, "admin")

    def login(self, username: str, password: str, code: str = "") -> dict:
        username = username.strip() if isinstance(username, str) else ""
        row = self.db.get_user_credentials(username) if accounts.check_username(username) is None else None
        ok = accounts.verify_password(password if isinstance(password, str) else "",
                                      row["password_hash"] if row else accounts.DUMMY_HASH)
        if not row or not ok:
            raise OpsError("bad_credentials", "wrong username or password", 401)
        if self.two_factor_state(row["id"])["on"]:
            if not code:
                raise OpsError("code_needed", "enter the code from your authenticator app", 401)
            self._check_second_step(row["id"], code, 401)
        token = secrets.token_urlsafe(32)
        self.db.create_session(row["id"], token, SESSION_DAYS)
        self.db.touch_login(row["id"])
        return {"token": token, "user": self._public_user(self.db.get_user(row["id"]))}

    def logout(self, token: str) -> dict:
        self.db.delete_session(token)
        return {"ok": True}

    def session_user(self, token: str) -> Optional[dict]:
        u = self.db.session_user(token, SESSION_DAYS)
        return self._public_user(u) if u else None

    # two-step sign-in (totp.py): the secret leaves the server once, while it is being set up
    def two_factor_state(self, user_id: int) -> dict:
        row = self.db.get_totp(user_id)
        on = bool(row and row["confirmed"])
        return {"on": on, "recovery_left": len(row["recovery"]) if on else 0}

    def _check_second_step(self, user_id: int, code, status: int = 403) -> None:
        """A code from the app or a recovery code; either is used up by this."""
        row = self.db.get_totp(user_id)
        step = totp.matching_step(row["secret"], code, row["last_step"]) if row else None
        if step is not None and self.db.use_totp_step(user_id, row["secret"], step):
            return
        spare = totp.recovery_hash(code)
        if spare and self.db.use_recovery_code(user_id, spare):
            return
        raise OpsError("bad_code", "that code isn't right, or was used already; wait for the next one. If none works, check "
                                   "that the clocks of your device and the server are right", status)

    def _check_password(self, user_id: int, password) -> dict:
        user = self.db.get_user(user_id)
        if not user:
            raise _not_found("user")
        if not accounts.verify_password(password if isinstance(password, str) else "", self.db.password_hash_of(user_id)):
            raise OpsError("bad_credentials", "the password is wrong", 403)
        return user

    def two_factor_start(self, user_id: int, password: str) -> dict:
        user = self._check_password(user_id, password)
        secret = totp.new_secret()
        if not self.db.start_totp(user_id, secret):
            raise OpsError("already_on", "two-step sign-in is already on; turn it off first to set up another device", 409)
        return {"secret": secret, "uri": totp.uri(secret, user["username"])}

    def two_factor_confirm(self, user_id: int, code: str, keep_token: Optional[str] = None) -> dict:
        row = self.db.get_totp(user_id)
        if not row or row["confirmed"]:
            raise OpsError("not_started", "start again: ask for a new QR code first", 409)
        step = totp.matching_step(row["secret"], code)
        if step is None:
            raise OpsError("bad_code", "that code isn't right. Check that the clocks of your device and the server are right", 403)
        codes = totp.new_recovery_codes()
        if not self.db.confirm_totp(user_id, row["secret"], step, [totp.recovery_hash(c) for c in codes]):
            raise OpsError("not_started", "start again: ask for a new QR code first", 409)
        self.db.delete_user_sessions(user_id, keep_token)          # the others came in with the password alone
        return {"recovery_codes": codes}

    def _both_steps(self, user_id: int, password: str, code: str) -> None:
        self._check_password(user_id, password)
        if not self.two_factor_state(user_id)["on"]:
            raise OpsError("not_on", "two-step sign-in is not on", 409)
        self._check_second_step(user_id, code)

    def two_factor_recovery(self, user_id: int, password: str, code: str) -> dict:
        self._both_steps(user_id, password, code)
        codes = totp.new_recovery_codes()
        self.db.set_recovery_codes(user_id, [totp.recovery_hash(c) for c in codes])
        return {"recovery_codes": codes}

    def two_factor_off(self, user_id: int, password: str, code: str) -> dict:
        self._both_steps(user_id, password, code)
        self.db.delete_totp(user_id)
        return {"ok": True}

    def change_password(self, user_id: int, current: str, new: str, keep_token: Optional[str] = None) -> dict:
        row = self.db.get_user(user_id)
        if not row:
            raise _not_found("user")
        creds = self.db.get_user_credentials(row["username"])
        if not accounts.verify_password(current if isinstance(current, str) else "", creds["password_hash"]):
            raise OpsError("bad_credentials", "the current password is wrong", 403)
        problem = accounts.check_password(new, row["username"])
        if problem:
            raise OpsError("invalid_account", problem)
        self.db.set_user_password(user_id, accounts.hash_password(new))
        self.db.delete_user_sessions(user_id, keep_token)          # other devices sign in again
        return {"ok": True}

    def avatar_set(self, user_id: int, image) -> dict:
        """Save the account's photo (a small JPEG or PNG ``data:`` URL), or remove it with an empty one."""
        try:
            data = accounts.clean_avatar(image) if image else ""
        except ValueError as exc:
            raise OpsError("invalid_image", str(exc)) from None
        self.db.set_avatar(user_id, data)
        return {"ok": True, "avatar": data}

    def prefs_update(self, user_id: int, changes: dict) -> dict:
        if not isinstance(changes, dict) or not changes:
            raise OpsError("invalid_pref", "no preferences given")
        user = self.db.get_user(user_id)
        if not user:
            raise _not_found("user")
        prefs = dict(user["prefs"])
        for key, value in changes.items():
            if key not in PREFS:
                raise OpsError("invalid_pref", f"unknown preference '{key}'", known=sorted(PREFS))
            kind, arg = PREFS[key]
            if kind == "enum":
                if value not in arg:
                    raise OpsError("invalid_pref", f"{key} must be one of: {', '.join(arg)}")
                prefs[key] = value
            elif kind == "lbuser":
                name = clean_user(value)
                if value and str(value).strip() and not name:
                    raise OpsError("invalid_pref", "that is not a ListenBrainz user name")
                if name:
                    prefs[key] = name
                else:
                    prefs.pop(key, None)
            else:
                try:
                    v = float(value)
                except (TypeError, ValueError):
                    raise OpsError("invalid_pref", f"{key} must be a number") from None
                if not arg[0] <= v <= arg[1]:
                    raise OpsError("invalid_pref", f"{key} must be between {arg[0]} and {arg[1]}")
                prefs[key] = v
        self.db.set_user_prefs(user_id, prefs)
        if prefs.get("listenbrainz_user") != user["prefs"].get("listenbrainz_user") and getattr(self.svc, "releases", None):
            self.db.songs_stale(user_id)
            self.svc.releases.request()                  # read what they play soon
        return {"ok": True, "prefs": prefs}

    def users_list(self) -> dict:
        out, two = [], self.db.totp_users()
        for u in self.db.list_users():
            account, source = tagger_link.owner_for(self.db, self.config, u["id"])
            out.append({**self._public_user(u), "two_factor": {"on": u["id"] in two}, "tagger_account": account, "tagger_source": source})
        return {"users": out}

    # ── the BPM Tagger account link (tagger_link.py) ──────────────────────────
    MAX_TAGGER_NAME = 80

    def _wake_claims(self) -> None:
        sender = getattr(self.svc, "tagger_claims", None)
        if sender:
            sender.request()

    def tagger_accounts(self) -> dict:
        """What the Users page offers for "BPM Tagger account": BPM Tagger's accounts (when the link is set up)
        and how the claims are doing."""
        sender = getattr(self.svc, "tagger_claims", None)
        out = {"configured": tagger_link.configured(self.config), "accounts": [], "error": None,
               "status": sender.status() if sender else None}
        if out["configured"]:
            try:
                out["accounts"] = [{k: a.get(k) for k in ("owner", "username", "role", "enabled", "whole_pool")}
                                   for a in tagger_link.TaggerClient(self.config).accounts()]
            except tagger_link.TaggerLinkError as e:
                out["error"] = {"code": e.code, "message": str(e)}
        return out

    def users_create(self, username: str, password: str, role: str = "user") -> dict:
        return {"user": self._make_user(username, password, role)}

    def _other_admin_needed(self, user: dict) -> None:
        if user["role"] == "admin" and self.db.count_admins() <= 1:
            raise OpsError("last_admin", "there must be at least one admin", 409)

    def users_update(self, user_id: int, changes: dict) -> dict:
        user = self.db.get_user(user_id)
        if not user:
            raise _not_found("user")
        if "role" in changes:
            if changes["role"] not in accounts.ROLES:
                raise OpsError("invalid_account", f"role must be one of: {', '.join(accounts.ROLES)}")
            if changes["role"] != "admin":
                self._other_admin_needed(user)
            self.db.set_user_role(user_id, changes["role"])
        if "two_factor" in changes:
            if changes["two_factor"] is not False:
                raise OpsError("invalid_account", "only the person can turn two-step sign-in on; here it can be turned off (false)")
            self.db.delete_totp(user_id)
        if "tagger_account" in changes:
            name = changes["tagger_account"]
            if name is not None and not isinstance(name, str):
                raise OpsError("invalid_account", "tagger_account must be a BPM Tagger user name, or empty")
            name = (name or "").strip()
            if len(name) > self.MAX_TAGGER_NAME:
                raise OpsError("invalid_account", "that BPM Tagger user name is too long")
            prefs = dict(user["prefs"])
            if name:
                prefs["tagger_account"] = name
            else:
                prefs.pop("tagger_account", None)       # back to the library login, if it points at BPM Tagger
            self.db.set_user_prefs(user_id, prefs)
        if "password" in changes:
            problem = accounts.check_password(changes["password"], user["username"])
            if problem:
                raise OpsError("invalid_account", problem)
            self.db.set_user_password(user_id, accounts.hash_password(changes["password"]))
            self.db.delete_user_sessions(user_id)
        account, source = tagger_link.owner_for(self.db, self.config, user_id)
        return {"user": {**self._public_user(self.db.get_user(user_id)), "two_factor": {"on": self.two_factor_state(user_id)["on"]}, "tagger_account": account,
                         "tagger_source": source}}

    def users_delete(self, user_id: int) -> dict:
        user = self.db.get_user(user_id)
        if not user:
            raise _not_found("user")
        self._other_admin_needed(user)
        self.db.delete_user(user_id)
        return {"ok": True}

    # ── settings ──────────────────────────────────────────────────────────────
    def settings_get(self) -> dict:
        keys = list(SETTINGS)
        return {"settings": {k: masked(self.config).get(k) for k in keys},
                "editable": {k: {"kind": v[0], "options": v[1] if v[0] == "enum" else None}
                             for k, v in SETTINGS.items()},
                "secrets": [k for k in keys if k in SECRET_KEYS]}

    def settings_update(self, changes: dict) -> dict:
        if not isinstance(changes, dict) or not changes:
            raise OpsError("invalid_setting", "no settings given")
        updates = {}
        for key, value in changes.items():
            if key not in SETTINGS:
                raise OpsError("unknown_setting", f"unknown or read-only setting '{key}'",
                               known=sorted(SETTINGS))
            kind, arg = SETTINGS[key]
            if kind == "secret":
                if value == MASK:
                    continue                         # the masked placeholder: leave unchanged
                updates[key] = None if value in (None, "") else str(value).strip()
                continue
            updates[key] = _coerce(key, value, kind, arg)
        accept = updates.get("auto_accept_threshold", self.config.get("auto_accept_threshold", 0.85))
        ask = updates.get("ask_threshold", self.config.get("ask_threshold", 0.55))
        if ask > accept:
            raise OpsError("invalid_setting", "ask_threshold cannot be above auto_accept_threshold")
        for key in ENV_DEFAULTS:
            if key in updates and updates[key] in (None, ""):
                updates[key] = None                      # forget the override
        self.config.update({k: (os.environ.get(ENV_DEFAULTS[k], "") if k in ENV_DEFAULTS else "") if v is None else v
                            for k, v in updates.items()})
        save_settings(self.settings_path, updates)
        reconnect = False
        if {"spotify_client_id", "spotify_client_secret"} & set(updates):
            reconnect = self.svc.client.set_credentials(self.config.get("spotify_client_id", ""),
                                                        self.config.get("spotify_client_secret", ""))
        if "catalog" in updates:
            deezer_health.reset()                        # look again now, whatever was concluded before
            self.cat.tick()
            if self.svc.releases:
                self.svc.releases.request()
        if {"bpm_tagger_url", "bpm_tagger_api_key"} & set(updates):
            self._wake_claims()                          # linked now: send what is waiting
        if {"releases_enabled", "suggest_artists", "suggest_songs", "suggest_stars", "suggest_plays"} & set(updates) and self.svc.releases:
            self.svc.releases.request()                  # switched on: look now, not in five minutes
        pipe = self.svc.pool.pipeline
        pipe.reload_settings()
        if {"ntfy_url", "ntfy_topic"} & set(updates):
            notifier = Notifier.from_config(self.config)
            pipe.notifier = notifier
            self.svc.sync.notifier = notifier
        restart_keys = set(RESTART_KEYS)
        if (self.config.get("analysis") or "").lower() == "api":
            restart_keys.add("bpm_tagger_url")          # ANALYSIS=api builds its BPM Tagger client at start
        return {"ok": True, "applied": sorted(updates),
                "restart_required": sorted(restart_keys & set(updates)), "spotify_reconnect": reconnect}

    RESTART_DELAY = 1.0

    def restart(self) -> dict:
        """Restart the whole service in place (Settings → Restart): downloads in progress are picked up again at
        start. Answers first, then restarts, so the caller gets its reply."""
        fn = getattr(self.svc, "request_restart", None)
        if not fn:
            raise OpsError("restart_unavailable", "restart only works when running as `music_grabber run`", 409)
        t = threading.Timer(self.RESTART_DELAY, fn)
        t.daemon = True
        t.start()
        return {"ok": True, "restarting": True}

    def test_deezer(self, arl: Optional[str] = None) -> dict:
        arl = arl if arl and arl != MASK else self.config.get("deezer_arl", "")
        if not arl:
            raise OpsError("arl_required", "no Deezer ARL configured")
        from .providers.deezer import DeezerProvider
        error = DeezerProvider({**self.config, "deezer_arl": arl.strip()}).verify()
        return {"ok": error is None, "message": "ARL accepted" if error is None else None, "error": error}

    def test_tagger(self, url: Optional[str] = None, key: Optional[str] = None) -> dict:
        """Check the BPM Tagger link (the saved one, or the URL and key typed in Settings) by listing its accounts."""
        cfg = dict(self.config)
        typed = bool(key and key != MASK)
        if url:
            cfg["bpm_tagger_url"] = _coerce("bpm_tagger_url", url, "str", None)
            if not typed and cfg.get("bpm_tagger_api_key") and not tagger_link.same_server(url, self.config.get("bpm_tagger_url") or ""):
                raise OpsError("key_needed", "this is another address than the saved one: type its API key too", 400)
        if typed:
            cfg["bpm_tagger_api_key"] = str(key).strip()
        if not tagger_link.configured(cfg):
            raise OpsError("tagger_not_configured", "set the BPM Tagger address and API key first", 409)
        try:
            n = len(tagger_link.TaggerClient(cfg).accounts())
        except tagger_link.TaggerLinkError as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, "message": f"Connected: {n} account{'s' if n != 1 else ''} on BPM Tagger"}

    def test_ntfy(self) -> dict:
        n = Notifier.from_config(self.config)
        if n is None:
            raise OpsError("ntfy_not_configured", "set NTFY_URL and NTFY_TOPIC first", 409)
        n.send_grabber("Music Grabber test", "ntfy is working.", priority="low", tags="white_check_mark")
        return {"ok": True}

    # ── Spotify ───────────────────────────────────────────────────────────────
    def spotify_status(self) -> dict:
        return self.svc.status()

    def spotify_authorize_url(self) -> dict:
        state = secrets.token_urlsafe(24)
        try:
            url = self.svc.authorize_url(state)
        except SpotifyError as exc:
            raise OpsError("spotify_not_configured", str(exc), 409) from None
        now = time.time()
        with self._lock:
            self._oauth_states = {s: t for s, t in self._oauth_states.items() if now - t < OAUTH_STATE_TTL}
            self._oauth_states[state] = now
        return {"url": url, "state": state}

    def spotify_callback(self, code: str, state: str) -> dict:
        """Finish the OAuth flow. ``state`` must be one we issued (single use)."""
        with self._lock:
            issued = self._oauth_states.pop(state or "", None)
        if issued is None or time.time() - issued >= OAUTH_STATE_TTL:
            raise OpsError("invalid_state", "unknown or expired login: start again", 400)
        if not code:
            raise OpsError("missing_code", "no authorization code", 400)
        try:
            self.svc.handle_callback(code)
        except SpotifyError as exc:
            raise OpsError("spotify_auth", str(exc), 502) from None
        return {"ok": True}

    def spotify_disconnect(self) -> dict:
        self.svc.client.disconnect()
        return {"ok": True}

    def spotify_playlists(self) -> dict:
        client = self.svc.client
        if not client.is_connected():
            raise OpsError("spotify_disconnected", "Spotify is not connected", 409)
        try:
            mine = client.get_my_playlists()
        except SpotifyAuthError as exc:
            raise OpsError("spotify_auth", str(exc), 401) from None
        except SpotifyError as exc:
            raise OpsError("spotify_error", str(exc), 502) from None
        watched = {p["spotify_id"] for p in self.db.list_playlists()}
        for p in mine:
            p["watched"] = p["spotify_id"] in watched
        return {"playlists": mine}

    def spotify_search(self, query: str) -> dict:
        client = self.svc.client
        if not client.is_connected():
            raise OpsError("spotify_disconnected", "Spotify is not connected", 409)
        try:
            return {"tracks": client.search_tracks(query, limit=20)}
        except SpotifyAuthError as exc:
            raise OpsError("spotify_auth", str(exc), 401) from None
        except SpotifyError as exc:
            raise OpsError("spotify_error", str(exc), 502) from None

    # ── browse the catalogue and queue from it ───────────────────────────
    def _catalog(self, fn, *a):
        try:
            return fn(*a)
        except CatalogError as exc:
            raise OpsError(*self._unreachable(str(exc))) from None

    def _unreachable(self, message: str) -> tuple:
        return ("catalog_unreachable" if self.cat.open_now() else "deezer_unreachable"), message, 502

    def _states(self, tracks: list) -> list:
        """Annotate catalogue tracks with what this app already knows: in the library, queued
        (with live progress), waiting in the inbox, or failed. Matching is by normalised title +
        artist (catalogue results carry no ISRC), against the library index and the queue. Songs of
        one album that share a title ("Interlude") are told apart: each file counts for one of them."""
        def key_of(x): return _norm_title(x.get("title")), _norm_artist(x.get("artist"))
        queue: dict = {}
        for it in self.db.get_queue_states():                             # newest first
            queue.setdefault(key_of(it), []).append(it)
        shared = Counter((key_of(t), t.get("album_id")) for t in tracks if t.get("album_id"))
        twins = {id(t) for t in tracks if shared.get((key_of(t), t.get("album_id")), 0) > 1}
        paths = {id(t): p for t, p in zip(tracks, self._library_paths(tracks, twins))}
        for t in tracks:
            mine = [i for i in queue.get(key_of(t), [])
                    if i["dz_track_id"] == str(t.get("dz_id")) or not (two_places(i, t) or (id(t) in twins and i["dz_track_id"]))]
            it = (next((i for i in mine if i["status"] not in GRAB_TERMINAL), None)
                  or next((i for i in mine if i["dz_track_id"] == str(t.get("dz_id"))), None) or (mine[0] if mine else None))
            path, state = paths[id(t)], {"kind": "none"}
            # Below: a finished download counts until the library lists it, but not once its file is gone.
            if it and it["status"] not in GRAB_TERMINAL:
                state = {"kind": "review" if it["status"] == "awaiting_user" else
                         ("queued" if it["status"] == "pending" else "active"),
                         "item_id": it["id"], "status": it["status"], "progress": it.get("progress") or 0}
            elif path or (it and it["status"] == "done" and it["final_path"] and os.path.exists(it["final_path"])):
                state = {"kind": "library"}
                row = path and self.db.library_view().by_path.get(path)
                if row:
                    state["play"] = self._play_view(row)      # so the web player can play it where it was found
            elif it and it["status"] in ("failed", "skipped"):
                state = {"kind": "failed" if it["status"] == "failed" else "none", "item_id": it["id"],
                         "error": it.get("error") or ""}
            t["state"] = state
        return tracks

    def _library_paths(self, tracks: list, twins: set) -> list:
        """The library file for each catalogue track, or None. ``twins`` are the ids of the tracks that share their
        title with another one of the same album: a file goes to the one at its own place first, then to any left over."""
        def look(t, accept):
            return library_match({"title": t.get("title"), "artist": t.get("artist"), "album": t.get("album"),
                                  "duration_ms": t.get("duration_ms"), "isrc": ""}, self.svc.index, 0.88, accept)
        def place(x): return x.get("disc_no") or 1, x.get("track_no")
        used: set = set()
        first = {}
        for t in tracks:
            if id(t) in twins and t.get("track_no"):
                p = look(t, lambda c, t=t: c["file_path"] not in used and place(c) == place(t))
                if p:
                    first[id(t)] = p
                    used.add(p)
        out = []
        for t in tracks:
            p = first.get(id(t))
            if not p and id(t) in twins:
                p = look(t, lambda c: c["file_path"] not in used)
                used.add(p)
            elif not p:
                p = look(t, lambda c, t=t: not other_song(c, t))
            out.append(p)
        return out

    def browse_search(self, query: str, kind: str = "track") -> dict:
        query = (query or "").strip()
        if not query:
            raise OpsError("query_required", "type something to search for")
        results = self._catalog(self.cat.search, kind, query)
        if kind == "track":
            self._states(results)
        return {"kind": kind, "query": query, "results": results}

    MAX_TOTAL_LOOKUPS = 12

    def browse_artist(self, dz_id: str) -> dict:
        page = self._catalog(self.cat.artist_page, str(dz_id))
        self._states(page["top"])
        self._ownership(page["artist"]["name"], page["albums"])
        return page

    def _ownership(self, artist: str, albums: list) -> None:
        """Mark each release with how much of it the library has: ``own_state`` is none, some (a count but no known
        length), partial (3 of 12) or full. An album is matched by title like the suggestions do (a "Deluxe" counts as the
        album), a single by its title among the artist's tracks. A release's length is looked up from Deezer only when
        you own part of it, at most a dozen per page view, and remembered."""
        per_album, titles = library_browse.owned_index(self.db.library_view(), artist)
        lookups = 0
        for a in albums:
            nt = title_key(a["title"])
            owned = sum(n for key, n in per_album.items() if key and suggest.same_album(nt, key))
            total = a.get("track_count") or self._totals.get(a["dz_id"])
            if owned == 0 and a.get("kind") == "single" and nt in titles:
                owned, total = 1, 1                      # the track is in the library, on some other album
            # Only Deezer is quick enough to ask for lengths while a page waits (MusicBrainz: one call a second).
            if owned and not total and lookups < self.MAX_TOTAL_LOOKUPS and is_deezer(a["dz_id"]) and self.cat.usable(a["dz_id"]):
                lookups += 1
                try:
                    total = self.cat.album_length(a["dz_id"])
                except CatalogError:
                    total = None
                if total:
                    self._totals[a["dz_id"]] = total
            a["owned"], a["owned_total"] = owned, total
            a["own_state"] = ("none" if not owned else "some" if not total else "full" if owned >= total else "partial")

    def browse_album(self, dz_id: str) -> dict:
        page = self._catalog(self.cat.album_page, str(dz_id))
        if page["tracks"]:
            self._totals[page["album"]["dz_id"]] = page["album"].get("track_count") or len(page["tracks"])
        self._states(page["tracks"])
        return page

    def browse_track_preview(self, dz_id: str) -> dict:
        """A track's 30-second preview, asked for when it is played: Deezer's preview links expire, and MusicBrainz has
        none (iTunes is asked for the same song)."""
        return {"url": self.cat.track_preview_url(str(dz_id)) if valid_id(dz_id) else ""}

    MAX_QUEUE_BATCH = 100

    def browse_queue(self, tracks: list, force: bool = False, requested_by: Optional[str] = None) -> dict:
        """Queue catalogue tracks. Already-owned tracks are skipped unless ``force``; a track
        already in flight is reported, not duplicated. Returns per-track outcomes and the new item
        ids (so the UI can offer undo)."""
        if not isinstance(tracks, list) or not tracks:
            raise OpsError("no_tracks", "nothing to queue")
        if len(tracks) > self.MAX_QUEUE_BATCH:
            raise OpsError("too_many", f"queue at most {self.MAX_QUEUE_BATCH} tracks at once")
        if not all(isinstance(t, dict) for t in tracks):
            raise OpsError("invalid_track", "each track must be an object")
        return self._queue_tracks(tracks, force, requested_by)

    def _queue_tracks(self, tracks: list, force: bool, requested_by: Optional[str]) -> dict:
        if not force:
            self._states(tracks)
        owner = tagger_link.owner_for_username(self.db, self.config, requested_by)
        out, ids = [], []
        for t in tracks:
            if not (t.get("title") and t.get("dz_id")):
                out.append({"dz_id": t.get("dz_id"), "result": "invalid"})
                continue
            kind = (t.get("state") or {}).get("kind")
            if owner:                       # their BPM Tagger library gets it, downloaded now or already here
                self.db.add_tagger_claim(owner, {"title": t["title"], "artist": t.get("artist") or "",
                                                 "isrc": t.get("isrc") or ""})
            if kind == "library" and not force:
                out.append({"dz_id": t["dz_id"], "result": "in_library"})
                continue
            meta = {"title": t["title"], "artist": t.get("artist") or "", "album": t.get("album") or "",
                    "album_artist": t.get("album_artist") or t.get("artist") or "",
                    "duration_ms": t.get("duration_ms"), "cover_url": t.get("cover_url") or "",
                    # Without its disc a number may only be a place in the list: the tag fill knows both.
                    "track_no": t.get("track_no") if t.get("disc_no") or not self.config.get("fill_metadata") else None,
                    "disc_no": t.get("disc_no"), "year": t.get("year"),
                    "isrc": str(t.get("isrc") or "").upper() if ISRC.fullmatch(str(t.get("isrc") or "").upper()) else "",
                    "requested_by": requested_by or None, "requested_for": owner}
            item_id = enqueue_track(self.db, self.svc, meta, dz_track_id=str(t["dz_id"]))
            if item_id is None:
                out.append({"dz_id": t["dz_id"], "result": "already_queued"})
            else:
                ids.append(item_id)
                out.append({"dz_id": t["dz_id"], "result": "queued", "item_id": item_id})
        if ids:
            self.svc.request_sync()
        if owner:
            self._wake_claims()
        return {"ok": True, "queued": len(ids), "item_ids": ids, "results": out}

    def browse_queue_album(self, dz_id: str, force: bool = False, requested_by: Optional[str] = None) -> dict:
        page = self._catalog(self.cat.album_page, str(dz_id))
        if not page["tracks"]:
            raise OpsError("no_tracks", "nothing to queue")
        return {**self._queue_tracks(page["tracks"], force, requested_by), "album": page["album"]["title"]}

    def undo_queue(self, item_ids: list) -> dict:
        """Cancel items that were just queued and are still pending (the toast's Undo)."""
        n = 0
        for i in item_ids or []:
            it = self.db.get_grab_item(int(i))
            if it and it["status"] == "pending":
                self.db.delete_grab(it["id"])
                n += 1
        return {"ok": True, "removed": n}

    # ── integration API: keys for other apps, and requests from them ──────────
    def keys_list(self) -> dict:
        return {"keys": self.db.list_api_keys()}

    def keys_create(self, name: str, scopes, created_by: str = "") -> dict:
        name = (name or "").strip()
        if not 1 <= len(name) <= 40 or not name.isprintable():
            raise OpsError("invalid_key", "a key needs a name of 1 to 40 characters")
        if isinstance(scopes, str):
            scopes = [s.strip() for s in scopes.split(",") if s.strip()]
        if not isinstance(scopes, (list, tuple)) or not scopes or any(s not in API_SCOPES for s in scopes):
            raise OpsError("invalid_key", f"scopes must be some of: {', '.join(API_SCOPES)}")
        key = KEY_PREFIX + secrets.token_urlsafe(32)
        try:
            row = self.db.create_api_key(name, key, sorted(set(scopes), key=API_SCOPES.index), created_by)
        except ValueError:
            raise OpsError("key_name_taken", "a key with that name already exists", 409) from None
        return {"key": row, "token": key}          # the only time the plain key is ever shown

    def keys_revoke(self, key_id: int) -> dict:
        if not self.db.revoke_api_key(int(key_id)):
            raise _not_found("key")
        return {"ok": True}

    def api_key_principal(self, token: str) -> Optional[dict]:
        """The principal for a presented API key (None for an unknown or revoked one)."""
        if not token.startswith(KEY_PREFIX):
            return None
        row = self.db.api_key_for(token)
        if not row:
            return None
        return {"id": None, "username": row["name"], "role": "key", "scopes": row["scopes"], "prefs": {}}

    def request_track(self, data: dict, requested_by: str) -> dict:
        """Queue one track for another app. Identify it by ``dz_id`` or ``isrc`` (exact), or by
        ``title`` + ``artist``. Already owned -> ``in_library``; already in flight -> ``already_queued``
        with that item's ``id`` and ``status`` (so the caller can follow it); the same ``source_ref``
        filed twice -> ``already_requested`` (idempotent). ``requested_for`` names the person in the
        calling app who asked (shown in the Queue; free text, at most 80 characters)."""
        ref = str(data.get("source_ref") or "").strip()[:200]
        who_for = str(data.get("requested_for") or "").strip()[:80] or None
        if ref:
            prev = self.db.find_request(requested_by, ref)
            if prev and prev["status"] not in ("failed", "skipped"):
                return {"ok": True, "result": "already_requested", "id": prev["id"], "status": prev["status"]}
        dz_id, isrc = str(data.get("dz_id") or "").strip(), str(data.get("isrc") or "").strip().upper()
        title, artist = str(data.get("title") or "").strip(), str(data.get("artist") or "").strip()
        if title and artist and is_deezer(dz_id) and not self.cat.usable(dz_id):
            dz_id = ""                                  # Deezer cannot say what this id is; the caller did
        if dz_id or (isrc and not (title and artist)):
            found = self._catalog(self.cat.track_page, dz_id or f"isrc:{isrc}")
            if not found:
                raise OpsError("not_found", "the catalogue has no such track", 404)
            dz_id, isrc = found["dz_id"], found.get("isrc") or isrc
            found["isrc"] = isrc
            meta = {k: found.get(k) for k in ("title", "artist", "album", "duration_ms", "cover_url", "track_no",
                                              "disc_no", "year", "isrc")}
        elif title and artist:
            meta = {"title": title, "artist": artist, "album": str(data.get("album") or "").strip(),
                    "duration_ms": data.get("duration_ms") if isinstance(data.get("duration_ms"), int) else None,
                    "isrc": isrc}
        else:
            raise OpsError("invalid_track", "send dz_id, isrc, or title and artist")
        meta["album_artist"] = meta["artist"]
        if not data.get("force") and library_match(
                {"title": meta["title"], "artist": meta["artist"], "album": meta.get("album"),
                 "duration_ms": meta.get("duration_ms"), "isrc": meta.get("isrc") or ""}, self.svc.index, 0.88):
            return {"ok": True, "result": "in_library"}
        item_id = enqueue_track(self.db, self.svc, {**meta, "requested_by": requested_by, "source_ref": ref or None,
                                                    "requested_for": who_for},
                                dz_track_id=dz_id)
        if item_id is None:
            held = self.db.find_inflight(meta)
            out = {"ok": True, "result": "already_queued"}
            if held:
                out.update(id=held["id"], status=held["status"])
            return out
        self.svc.request_sync()
        return {"ok": True, "result": "queued", "id": item_id, "status": "pending"}

    REQUEST_FIELDS = ("id", "status", "progress", "title", "artist", "album", "error", "source_ref",
                      "requested_by", "requested_for", "created_at", "updated_at")
    MAX_STATUS_IDS = 200

    def _request_view(self, item: dict) -> dict:
        """What an integration may see of a queue item: no temp paths; the finished file as a path
        relative to the music folder (``path``) so an app sharing that folder can find it; and
        ``needs_choice`` when a person has to pick a candidate in the Inbox."""
        out = {k: item.get(k) for k in self.REQUEST_FIELDS}
        out["needs_choice"] = item.get("status") == "awaiting_user"
        path = None
        final, root = item.get("final_path") or "", self.config.get("music_dir") or ""
        if final and item.get("status") == "done" and root:
            try:
                rel = os.path.relpath(os.path.realpath(final), os.path.realpath(root))
                if not rel.startswith(".."):
                    path = rel.replace(os.sep, "/")
            except ValueError:
                path = None
        out["path"] = path
        return out

    def request_status(self, item_id: int) -> dict:
        """One queue item as an integration sees it. Any key with the ``request`` scope may read any
        item's status: an ``already_queued`` answer hands out ids of items another caller filed."""
        item = self.db.get_grab_item(int(item_id))
        if not item:
            raise _not_found("request")
        return self._request_view(item)

    def request_statuses(self, raw_ids) -> dict:
        """Several requests at once (``ids=1,2,3``; at most ``MAX_STATUS_IDS``). Unknown ids are left out."""
        ids = []
        for part in str(raw_ids or "").split(","):
            part = part.strip()
            if part.isdigit():
                ids.append(int(part))
        if not ids:
            raise OpsError("no_ids", "send ids=1,2,3")
        if len(ids) > self.MAX_STATUS_IDS:
            raise OpsError("too_many", f"ask for at most {self.MAX_STATUS_IDS} ids at once")
        return {"requests": [self._request_view(i) for i in self.db.get_grab_items(sorted(set(ids)))]}

    def library_has(self, data: dict) -> dict:
        title, artist, isrc = (str(data.get(k) or "").strip() for k in ("title", "artist", "isrc"))
        if not (isrc or (title and artist)):
            raise OpsError("invalid_track", "send isrc, or title and artist")
        have = library_match({"title": title, "artist": artist, "album": str(data.get("album") or ""),
                              "duration_ms": data.get("duration_ms") if isinstance(data.get("duration_ms"), int) else None,
                              "isrc": isrc}, self.svc.index, 0.88)
        return {"have": bool(have)}

    # ── new releases from your artists (docs/plans/integration-and-suggestions.md, part 2) ──
    def releases_feed(self, user_id: int, days=0) -> dict:
        from .releases import NEW_DAYS
        days = int(days) if str(days).isdigit() and 0 < int(days) <= 365 else NEW_DAYS
        since = (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()
        rel = self.svc.releases if self.config.get("releases_enabled") else None
        items = [{k: r[k] for k in ("dz_artist_id", "dz_album_id", "title", "kind", "release_date", "cover_url",
                                    "artist_name")} for r in self.db.release_feed(user_id, since)] if rel else []
        return {"enabled": rel is not None, "days": days, "releases": items,
                "status": rel.status() if rel else None,
                "following": [p["dz_artist_id"] for p in self.db.get_artist_prefs(user_id) if p["follow"]]}

    def releases_refresh(self) -> dict:
        if self.svc.releases is None or not self.config.get("releases_enabled"):
            raise OpsError("releases_disabled", "new releases are off: turn them on in Settings (RELEASES_ENABLED)", 409)
        threading.Thread(target=self.svc.releases.run_to_completion, daemon=True, name="releases-refresh").start()
        return {"ok": True, "started": True}

    def artist_pref_set(self, user_id: int, dz_id: str, data: dict) -> dict:
        dz_id = str(dz_id or "").strip()
        if not valid_id(dz_id):
            raise OpsError("invalid_artist", "that is not a catalogue artist id")
        changes = {k: data[k] for k in ("follow", "hide_releases", "hide_suggestions") if k in data}
        if not changes or any(not isinstance(v, bool) for v in changes.values()):
            raise OpsError("invalid_pref", "send follow, hide_releases and/or hide_suggestions as true or false")
        name = str(data.get("name") or "").strip()[:200]
        if not name:
            known = next((p["name"] for p in self.db.get_artist_prefs(user_id) if p["dz_artist_id"] == dz_id), "")
            name = known or self._artist_name(dz_id)
        pref = self.db.set_artist_pref(user_id, dz_id, name, changes)
        if changes.get("follow") and self.svc.releases:
            self.svc.releases.request()
        return {"ok": True, "pref": pref}

    def _artist_name(self, dz_id: str) -> str:
        with self.db._connect() as conn:
            cached = conn.execute("SELECT artist_name FROM release_cache WHERE dz_artist_id=? LIMIT 1", (dz_id,)).fetchone()
        if cached:
            return cached[0]
        return self._catalog(self.cat.artist_page, dz_id)["artist"]["name"]

    def artist_prefs(self, user_id: int) -> dict:
        return {"prefs": self.db.get_artist_prefs(user_id)}

    def release_dismiss(self, user_id: int, album_id: str, on: bool = True) -> dict:
        if not valid_id(album_id):
            raise OpsError("invalid_release", "that is not a catalogue album id")
        self.db.dismiss_item(user_id, "release", str(album_id), on)
        return {"ok": True}

    def releases_hidden(self, user_id: int) -> dict:
        prefs = [p for p in self.db.get_artist_prefs(user_id) if p["hide_releases"]]
        return {"artists": prefs, "releases": self.db.dismissed_releases(user_id)}

    def suggestions(self, user_id: int) -> dict:
        """Songs to try, artists you may like and gaps in artists you own, each behind its own switch, and what they are
        based on. Reads the cache only: nothing here asks Deezer or ListenBrainz."""
        on = bool(self.config.get("releases_enabled"))
        gaps_on, artists_on = on and bool(self.config.get("suggest_gaps", True)), on and bool(self.config.get("suggest_artists", True))
        songs_on = on and bool(self.config.get("suggest_songs", True))
        songs = [t for t in self._states(suggest.songs(self.db, user_id)) if t["state"]["kind"] != "library"] if songs_on else []
        played = suggest.plays(self.db, user_id) if on else {}
        return {"enabled": on, "gaps_enabled": gaps_on, "artists_enabled": artists_on, "songs_enabled": songs_on,
                "songs": songs, "played": suggest.unowned(self.db, user_id) if artists_on else [],
                "based_on": {"plays": sum(a["plays"] for a in played.values()),
                             "source": next((a["source"] for a in played.values()), ""),
                             "top": [a["name"] for a in list(played.values())[:3]],
                             "likes": bool(on and suggest.taste(self.db, user_id))},
                "gaps": suggest.gaps(self.db, user_id) if gaps_on else [],
                "artists": suggest.artists(self.db, user_id) if artists_on else [],
                "status": self.svc.releases.status() if on and self.svc.releases else None}

    def suggest_dismiss(self, user_id: int, kind: str, ref: str, on: bool = True) -> dict:
        if kind not in ("album", "artist", "song") or not valid_id(ref):
            raise OpsError("invalid_suggestion", "kind must be album, artist or song, with a catalogue id")
        self.db.dismiss_item(user_id, kind, str(ref), on)
        return {"ok": True}

    def suggest_hidden(self, user_id: int) -> dict:
        d = self.db.dismissed_suggestions(user_id)
        d["artists"] = [p for p in self.db.get_artist_prefs(user_id) if p["hide_suggestions"]] + d["artists"]
        return d

    # ── Wrapped: a year of listening from ListenBrainz ────────────────────────
    @property
    def wrapped(self):
        if self._wrapped is None:
            from .wrapped import WrappedService
            self._wrapped = WrappedService(self.db)
        return self._wrapped

    def _lb_user(self, user_id: int) -> str:
        user = self.db.get_user(user_id) if user_id else None
        return clean_user((user or {}).get("prefs", {}).get("listenbrainz_user"))

    def wrapped_years(self, user_id: int) -> dict:
        """Which years can be opened. Without a ListenBrainz name it only says when this year's opens."""
        from .wrapped import is_open, opens_on
        lb_user, tz = self._lb_user(user_id), self.wrapped.tz
        if not lb_user:
            now = self.wrapped.clock()
            year = now.astimezone(tz).year
            return {"listenbrainz_user": "", "years": [], "current_year": year, "current_open": is_open(year, now, tz),
                    "current_opens": opens_on(year, tz).date().isoformat()}
        try:
            return {"listenbrainz_user": lb_user, **self.wrapped.years(lb_user)}
        except ListenBrainzError as exc:
            raise OpsError("listenbrainz_user_unknown" if exc.not_found else "listenbrainz_unreachable", str(exc),
                           404 if exc.not_found else 502) from None

    def wrapped_year(self, user_id: int, year, refresh: bool = False) -> dict:
        lb_user, year = self._wrapped_open(user_id, year)
        others = [(u["username"], clean_user(u.get("prefs", {}).get("listenbrainz_user"))) for u in self.db.list_users()
                  if u["id"] != user_id]
        return {"year": year, "listenbrainz_user": lb_user, **self.wrapped.year(lb_user, year, force=refresh, others=others)}

    def _wrapped_open(self, user_id: int, year) -> tuple[str, int]:
        """The account's ListenBrainz name and the year, once that year's Wrapped may be opened."""
        from .wrapped import is_open, opens_on
        lb_user = self._lb_user(user_id)
        if not lb_user:
            raise OpsError("no_listenbrainz_user", "add your ListenBrainz user name on your Me page or in Account", 409)
        try:
            year = int(year)
        except (TypeError, ValueError):
            raise OpsError("invalid_year", "the year must be a number") from None
        tz, now = self.wrapped.tz, self.wrapped.clock()
        if year < 2000 or year > now.astimezone(tz).year:
            raise OpsError("invalid_year", "no Wrapped for that year", 404)
        if not is_open(year, now, tz):
            opens = opens_on(year, tz).date().isoformat()
            raise OpsError("not_yet", f"the {year} Wrapped opens on {opens}", 409, opens=opens)
        return lb_user, year

    def wrapped_top_tracks(self, user_id: int, year, n=50) -> dict:
        """The year's most played tracks, each matched to the library: what the player can play, and what is
        missing (deleted, never grabbed, or only ever streamed) so it can be found again."""
        lb_user, year = self._wrapped_open(user_id, year)
        try:
            n = max(1, min(int(n), 100))
        except (TypeError, ValueError):
            raise OpsError("invalid_count", "n must be a number", 400) from None
        ranked = self.wrapped.top_tracks(lb_user, year, n)
        if ranked is None:
            return {"state": "fetching", "year": year, "tracks": [], "found": 0, "missing": 0}
        tracks = self._in_library(ranked)
        found = sum(1 for t in tracks if t["play"])
        return {"state": "ready", "year": year, "tracks": tracks, "found": found, "missing": len(tracks) - found}

    def _in_library(self, ranked: list[dict]) -> list[dict]:
        """Ranked listens (``rank_tracks``), each with ``play``: the library file the player can play, or None."""
        tracks = []
        for i, t in enumerate(ranked, 1):
            path = library_match({"title": t["title"], "artist": t["artist"], "album": t["album"],
                                  "duration_ms": t["duration_ms"], "isrc": t["isrc"]}, self.svc.index, 0.88)
            row = self.db.library_track(path) if path else None
            tracks.append({"rank": i, "title": t["title"], "artist": t["artist"], "plays": t["plays"],
                           "cover_url": t["cover_url"], "play": self._play_view(row) if row else None})
        return tracks

    # ── listening insights: week by week, from the same listens ───────────────
    @property
    def weekly(self):
        if self._weekly is None or self._weekly.w is not self.wrapped:
            from .weekly import Weeks
            self._weekly = Weeks(self.wrapped)
        return self._weekly

    def weeks(self, user_id: int, refresh: bool = False) -> dict:
        """The weeks with plays, newest first, back to the start of last year."""
        lb_user = self._lb_user(user_id)
        if not lb_user:
            return {"listenbrainz_user": "", "state": "ready", "weeks": [], "current": self.weekly.current().isoformat(),
                    "reading": False, "fetched": 0, "error": "", "updated_at": ""}
        return {"listenbrainz_user": lb_user, **self.weekly.listing(lb_user, force=refresh)}

    def week(self, user_id: int, start) -> dict:
        """One week's numbers. ``start`` is its Monday (YYYY-MM-DD) or ``current``."""
        lb_user = self._lb_user(user_id)
        if not lb_user:
            raise OpsError("no_listenbrainz_user", "add your ListenBrainz user name on your Me page or in Account", 409)
        try:
            day = self.weekly.current() if start == "current" else date.fromisoformat(str(start))
        except ValueError:
            raise OpsError("invalid_week", "a week is named by its Monday, as YYYY-MM-DD") from None
        if day.weekday() != 0 or not self.weekly.first() <= day <= self.weekly.current():
            raise OpsError("invalid_week", "no such week: it must be a Monday, from last year up to now", 404)
        out = self.weekly.week(lb_user, day)
        if out["state"] == "ready":
            out["tracks"] = self._in_library(out["tracks"])
        return {"listenbrainz_user": lb_user, **out}

    def wrapped_media(self, user_id: int, year) -> dict:
        """Sound and pictures for the story: a Deezer preview and cover for the top tracks, a photo for the top
        artists the library match has none for. Looked up on Deezer once and kept for six hours."""
        out = self.wrapped_year(user_id, year)
        if out["state"] != "ready":
            return {"state": out["state"], "tracks": [], "artists": []}
        key, now = (out["listenbrainz_user"].casefold(), out["year"]), time.time()
        hit = self._media.get(key)
        if hit and now - hit[0] < 6 * 3600:
            return hit[1]
        w = out["wrapped"]
        tracks, artists = [], []
        for t in (w.get("top_tracks") or [])[:5]:
            # Deezer's advanced search often finds nothing; the plain one then needs the artist and title to match.
            found = (self._dz_first("track", 'artist:"%s" track:"%s"' % (t["artist"], t["title"]), t["artist"], t["title"])
                     or self._dz_first("track", "%s %s" % (t["artist"], t["title"]), t["artist"], t["title"], strict=True) or {})
            tracks.append({"title": t["title"], "artist": t["artist"], "preview_url": found.get("preview_url", ""),
                           "cover_url": found.get("cover_url", ""), "dz_id": found.get("dz_id", "")})
        for a in (w.get("top_artists") or [])[:5]:
            found = {} if a.get("image_url") else (self._dz_first("artist", a["name"], a["name"]) or {})
            artists.append({"name": a["name"], "image_url": a.get("image_url") or found.get("image_url", ""),
                            "dz_id": a.get("dz_id") or found.get("dz_id", "")})
        res = {"state": "ready", "tracks": tracks, "artists": artists}
        self._media[key] = (now, res)
        return res

    def _dz_first(self, kind: str, query: str, artist: str, title: str = "", strict: bool = False) -> Optional[dict]:
        """The first Deezer hit whose artist (and title) match, else (unless ``strict``) for a track the first hit."""
        try:
            hits = self.cat.search(kind, query, 5)
        except CatalogError:
            return None
        want_a, want_t = normalize_artist(artist), normalize_title(title)
        for h in hits:
            got_a = normalize_artist(h.get("artist") or h.get("name") or "")
            if (got_a == want_a or (want_a and want_a in got_a)) and (not title or normalize_title(h.get("title")) == want_t):
                return h
        return hits[0] if hits and kind == "track" and not strict else None

    # ── the web player (plays the library through the Subsonic server) ─────────
    def player(self, user_id: int = 0):
        """The SubsonicPlayer for an account: its own Navidrome login when it has one, else the installation's
        (NAVIDROME_* or LIBRARY_*). None when there is neither."""
        login = self.db.get_user_subsonic(user_id)
        url = login and (login["url"] or default_subsonic_url(self.config))
        if login and url:
            key = (url, login["username"], login["password"])
            cached = self._players.get(user_id)
            if not cached or cached[0] != key:
                from .player import SubsonicPlayer
                cached = self._players[user_id] = (key, SubsonicPlayer(url, user=login["username"],
                                                                       password=login["password"], label="account"))
            return cached[1]
        if user_id > 0 and not self.db.get_user(user_id):
            return None                                  # a stream link outliving its account is not a way in
        if self._player is None:
            self._player = build_player(self.config) or False
        return self._player or None

    def player_info(self, user_id: int = 0) -> dict:
        p = self.player(user_id)
        return {"enabled": p is not None, "server": p.label if p else None, "can_edit": p is not None and self._own_player(user_id),
                "can_share": p is not None and p.can_share}

    def _own_player(self, user_id: int) -> bool:
        """Whether what this account changes on the music server is its own to change: it has its own login there, or it
        is an administrator (or the API token), whose login the installation's is."""
        if not user_id or self.db.get_user_subsonic(user_id):
            return True
        return (self.db.get_user(user_id) or {}).get("role") == "admin"

    def _need_own_player(self, user_id: int = 0):
        """The player, for what leaves something behind on the server (stars, ratings, playlists, shares, the queue).
        An account without its own login listens through the installation's, but that one's things are not its own."""
        p = self._need_player(user_id)
        if not self._own_player(user_id):
            raise OpsError("own_login_needed", "add your own music server login in Account to do this", 403)
        return p

    def _on_song(self, path: str, user_id: int, fn):
        """(song id, ``fn(player, song id)``) for a library file. A song the server no longer knows under the id
        kept for it is looked up once more."""
        path = str(path or "")
        for last in (False, True):
            sid, p = self.player_song(path, user_id)["id"], self._need_player(user_id)
            try:
                return sid, fn(p, sid)
            except SubsonicError as exc:
                if last or not (exc.code == 70 or exc.status == 404) or not p.forget(path):
                    raise

    def link_secret(self, base: bytes, user_id: int) -> bytes:
        """What an account's stream, cover and download links are signed with: a new password makes the old ones void."""
        return hmac.new(base, self.db.password_hash_of(user_id).encode(), "sha256").digest() if user_id else base

    # ── an account's own Navidrome login (the player and the stars use it) ────
    def _need_account(self, user_id: int) -> None:
        if not user_id:
            raise OpsError("no_account", "the shared API token has no account; sign in with one", 409)

    def subsonic_login(self, user_id: int) -> dict:
        """What the Account page shows: never the password, only whether one is saved."""
        self._need_account(user_id)
        login = self.db.get_user_subsonic(user_id) or {}
        return {"url": login.get("url", ""), "username": login.get("username", ""), "password_set": bool(login),
                "default_url": default_subsonic_url(self.config), "updated_at": login.get("updated_at")}

    def _subsonic_login_check(self, user_id: int, url, username, password) -> tuple[str, str, str, dict]:
        """Validate a Navidrome login and ping the server with it; returns (url, username, password, ping reply).
        An empty password stands for the saved one."""
        self._need_account(user_id)
        url = str(url or "").strip().rstrip("/")
        username = str(username or "").strip()
        password = password if isinstance(password, str) else ""
        password_kept = not password
        if url and (re.search(r"[\s\\?#@\x00-\x1f\x7f]", url) or not server_key(url)):
            raise OpsError("invalid_login", "the server address must be like http://server:4533, with nothing after the path")
        if not username or len(username) > 128 or len(url) > 500 or len(password) > 500:
            raise OpsError("invalid_login", "enter your user name and password on the music server")
        saved = self.db.get_user_subsonic(user_id)
        if not password:
            if not saved:
                raise OpsError("invalid_login", "enter your password on the music server")
            password = saved["password"]
        server = url or default_subsonic_url(self.config)
        if not server:
            raise OpsError("invalid_login", "enter the server address: this installation has no music server set")
        if password_kept and server_key(server) != server_key(saved["url"] or default_subsonic_url(self.config)):
            raise OpsError("invalid_login", "the server address is another one now: enter your password again")
        try:
            reply = subsonic_call(server, "ping", timeout=10, user=username, password=password)
        except SubsonicError as exc:
            if exc.code in (40, 41, 42, 43, 44) or exc.status in (401, 403):
                raise OpsError("bad_login", "the music server refused that user name or password. BPM Tagger and Browsy want the password they make for apps", 400) from None
            raise OpsError("subsonic_unreachable", f"could not reach the server: {exc}", 502) from None
        return url, username, password, reply

    def subsonic_login_test(self, user_id: int, url, username, password) -> dict:
        """Check a Navidrome login without saving it: what the Test button on the Account page does."""
        url, _, _, reply = self._subsonic_login_check(user_id, url, username, password)
        return {"ok": True, "server": url or default_subsonic_url(self.config),
                "type": str(reply.get("type") or ""), "version": str(reply.get("serverVersion") or reply.get("version") or "")}

    def subsonic_login_set(self, user_id: int, url, username, password) -> dict:
        """Save an account's Navidrome login once the server accepts it. An empty password keeps the saved one."""
        url, username, password, _ = self._subsonic_login_check(user_id, url, username, password)
        self.db.set_user_subsonic(user_id, url, username, password)
        self._players.pop(user_id, None)
        releases = getattr(self.svc, "releases", None)
        if releases:
            self.db.songs_stale(user_id)
            releases.request()                           # read their stars and plays soon
        return {"ok": True, **self.subsonic_login(user_id)}

    def subsonic_login_remove(self, user_id: int) -> dict:
        self._need_account(user_id)
        self.db.delete_user_subsonic(user_id)
        self._players.pop(user_id, None)
        return {"ok": True, **self.subsonic_login(user_id)}

    @staticmethod
    def _play_view(r: dict) -> dict:
        return {"path": r["path"], "title": r.get("title") or r["path"].rsplit("/", 1)[-1],
                "artist": r.get("artist") or r.get("album_artist") or "", "album": r.get("album") or "",
                "duration_ms": r.get("duration_ms")}

    def player_artist(self, name: str) -> dict:
        """Every track an artist is credited on: their own albums first (newest first, as the artist page lists
        them), then what they appear on; each album in disc and track order."""
        key = library_browse.akey(str(name or ""))
        rows = self.db.library_view().by_artist.get(key)
        if not key or not rows:
            raise _not_found("artist")
        rows = sorted(rows, key=lambda r: (library_browse.akey(library_browse.owner_of(r)) != key, -(r.get("year") or 0),
                                 library_browse.albkey(r.get("album")), *library_browse.disc_order(r)))
        return {"tracks": [self._play_view(r) for r in rows]}

    def player_random(self, n=100) -> dict:
        try:
            n = max(1, min(int(n), 500))
        except (TypeError, ValueError):
            raise OpsError("invalid_count", "n must be a number", 400) from None
        return {"tracks": [self._play_view(r) for r in self.db.library_random(n)]}

    def player_similar(self, path: str, n=40) -> dict:
        """Artists like this track's (Deezer's "fans also like"), each marked as in your library or not, and a mix of
        your own tracks by those you have: up to three each, one artist after another, for a radio after this track."""
        try:
            n = max(1, min(int(n), 200))
        except (TypeError, ValueError):
            raise OpsError("invalid_count", "n must be a number", 400) from None
        rel = self.library_related(path)
        by_artist = self.db.library_view().by_artist
        related, pools = [], []
        for a in rel["related"]:
            mine = by_artist.get(library_browse.akey(a["name"]), [])
            related.append({**a, "in_library": bool(mine), "tracks": len(mine)})
            if mine:
                pools.append(random.sample(mine, min(3, len(mine))))
        out, seen = [], {str(path)}
        for turn in range(3):
            for pool in pools:
                if turn < len(pool) and pool[turn]["path"] not in seen:
                    seen.add(pool[turn]["path"])
                    out.append(self._play_view(pool[turn]))
        return {"found": rel["found"], "artist": rel["artist"], "related": related, "tracks": out[:n]}

    def _need_player(self, user_id: int = 0):
        p = self.player(user_id)
        if p is None:
            raise OpsError("player_off", "the player needs a Subsonic server: add your login in Account, or "
                           "set NAVIDROME_URL, NAVIDROME_USER and NAVIDROME_PASS (or LIBRARY_INDEX=opensubsonic)", 409)
        return p

    def player_song(self, path: str, user_id: int = 0) -> dict:
        """The server's song id for one library file."""
        p = self._need_player(user_id)
        row = self.db.library_track(str(path or ""))
        if not row:
            raise _not_found("track")
        try:
            sid = p.song_id(row["path"], self.db.library_tags([row["path"]]).get(row["path"]), row.get("title") or "")
        except SubsonicError as exc:
            raise OpsError("subsonic_error", str(exc), 502) from None
        if not sid:
            raise OpsError("not_on_server", "the Subsonic server has no song for this file (yet)", 404)
        return {"id": sid}

    def player_song_state(self, path: str, user_id: int = 0) -> dict:
        """A track's song id, the account's star and rating (None when the server can't say) and its loudness:
        the server's ReplayGain, else the file's own ReplayGain tags (track gain and peak), else None."""
        try:
            sid, st = self._on_song(path, user_id, lambda p, sid: p.song_state(sid))
        except SubsonicError:
            sid, st = self.player_song(path, user_id)["id"], {"starred": None, "rating": None, "replay_gain": None}
        if not st.get("replay_gain"):
            st["replay_gain"] = self._file_gain(str(path or ""))
        return {"id": sid, **st}

    def _file_gain(self, path: str) -> Optional[dict]:
        root = self.config.get("library_dir") or self.config.get("music_dir") or ""
        full = os.path.realpath(os.path.join(root, path)) if root and path else ""
        if not full or not full.startswith(os.path.realpath(root) + os.sep) or not os.path.isfile(full):
            return None
        from .analysis import read_analysis
        got = read_analysis(full)
        if "gain_db" not in got:
            return None
        return {"track_gain": got["gain_db"], **({"track_peak": got["peak"]} if "peak" in got else {})}

    def player_star(self, path: str, starred: bool, user_id: int = 0) -> dict:
        """Star or unstar a track on the account's own Subsonic login (stars shape its suggestions)."""
        self._need_own_player(user_id)
        try:
            self._on_song(path, user_id, lambda p, sid: p.star(sid, bool(starred)))
        except SubsonicError as exc:
            raise OpsError("subsonic_error", str(exc), 502) from None
        return {"ok": True, "starred": bool(starred)}

    def player_rate(self, path: str, rating, user_id: int = 0) -> dict:
        """Rate a track 1 to 5 stars on the account's Subsonic login; 0 clears it."""
        try:
            rating = int(rating)
        except (TypeError, ValueError):
            rating = -1
        if not 0 <= rating <= 5:
            raise OpsError("invalid_rating", "rating must be 0 to 5", 400)
        self._need_own_player(user_id)
        try:
            self._on_song(path, user_id, lambda p, sid: p.rate(sid, rating))
        except SubsonicError as exc:
            raise OpsError("subsonic_error", str(exc), 502) from None
        return {"ok": True, "rating": rating}

    def player_open(self, song_id: str, range_header: str = "", user_id: int = 0, bitrate: int = 0, offset: int = 0):
        """The server's audio response for a song id (the API relays it and closes it)."""
        try:
            return self._need_player(user_id).open_stream(str(song_id), range_header, int(bitrate or 0), int(offset or 0))
        except SubsonicError as exc:
            raise OpsError("subsonic_error", str(exc), 502) from None

    def player_track(self, path: str, user_id: int = 0) -> dict:
        """What the full-screen player shows for one library track: its tags, every artist it credits and its
        lyrics (the Subsonic server's first, LRCLIB's otherwise; ``None`` when neither has them)."""
        row = self.db.library_track(str(path or ""))
        if not row:
            raise _not_found("track")
        try:
            st = self.player_song_state(row["path"], user_id)
            mine = {"starred": st["starred"], "rating": st["rating"]}
        except OpsError:
            mine = {"starred": None, "rating": None}                 # not on the server (yet): nothing to star
        return {**self._play_view(row), "album_artist": library_browse.owner_of(row), "year": row.get("year"),
                "track_no": row.get("track_no"), "disc_no": row.get("disc_no"),
                "artists": library_browse.credited(row), "lyrics": self._track_lyrics(row, user_id), **mine}

    def _track_lyrics(self, row: dict, user_id: int = 0) -> Optional[dict]:
        path = row["path"]
        key = (user_id if self.db.get_user_subsonic(user_id) else 0, path)      # an account's own server speaks to it alone
        if key in self._lyrics:
            self._lyrics.move_to_end(key)
            return self._lyrics[key]
        found, reached = None, True
        if self.player(user_id) is not None:
            try:
                _, found = self._on_song(path, user_id, lambda p, sid: p.lyrics(sid))
                if found:
                    found["source"] = "server"
            except (OpsError, SubsonicError):
                reached = False                          # try LRCLIB now; ask the server again next time
        if not found:
            got = lrclib.fetch_lyrics(row.get("artist") or row.get("album_artist") or "", row.get("title") or "",
                                      row.get("album") or "", row.get("duration_ms"))
            if got and got.get("instrumental"):
                found = {"synced": False, "lines": [], "instrumental": True, "source": "lrclib"}
            elif got:
                lines = lrclib.parse_lrc(got["synced"]) if got.get("synced") else []
                found = ({"synced": True, "lines": lines} if lines else
                         {"synced": False, "lines": [{"t": None, "text": t.strip()} for t in got["plain"].splitlines()]})
                found["source"] = "lrclib"
        if found or reached:
            self._lyrics[key] = found
            while len(self._lyrics) > 200:
                self._lyrics.popitem(last=False)
        return found

    def player_scrobble(self, path: str, submission: bool, user_id: int = 0) -> dict:
        """Records the play on the account's own Navidrome login when it has one, so it counts as theirs."""
        try:
            self._on_song(path, user_id, lambda p, sid: p.scrobble(sid, bool(submission)))
        except SubsonicError as exc:
            raise OpsError("subsonic_error", str(exc), 502) from None
        return {"ok": True}

    # ── browsing the Subsonic server: shelves, favourites, genres, its playlists ──
    # The server's lists name songs by its own ids; the player plays library files. Each server song is named as one of
    # our files by the playlist mirror's rules, run the other way (same path, path suffix, ISRC, artist + title near
    # the duration). A song that names no file exactly is left out and counted as ``missing``.
    def _library_matcher(self) -> tuple:
        """(SongIndex over the library, its rows by path), rebuilt when the library changed."""
        view, held = self.db.library_view(), self._matcher
        if held is None or held[0] is not view:
            from .mirror import SongIndex
            songs = [{"id": r["path"], "path": r["path"], "isrc": r.get("isrc"), "title": r.get("title"),
                      "artist": r.get("artist"), "duration": str((r.get("duration_ms") or 0) // 1000 or "")} for r in view.rows]
            held = self._matcher = (view, SongIndex(songs))
        return held[1], view.by_path

    def _server_call(self, fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except SubsonicError as exc:
            if exc.code == 70:
                raise _not_found("item") from None
            raise OpsError("subsonic_error", str(exc), 502) from None

    def _server_tracks(self, p, songs: list) -> tuple[list[dict], int]:
        """The library tracks a server's songs name, in its order (each with ``pos``, its place in the server's
        list), and how many named none of our files."""
        index, rows = self._library_matcher()
        out, missing = [], 0
        for pos, s in enumerate(songs):
            isrc = s.get("isrc")
            isrc = isrc[0] if isinstance(isrc, list) and isrc else isrc
            dur = s.get("duration")
            path = index.find(s.get("path") or "", {
                "isrc": isrc if isinstance(isrc, str) else None, "norm_artist": normalize_artist(s.get("artist")),
                "norm_title": normalize_title(s.get("title")),
                "duration_ms": int(dur) * 1000 if isinstance(dur, (int, float)) and not isinstance(dur, bool) else None})
            if not path or path not in rows:
                missing += 1
                continue
            p.remember(path, s.get("id"))
            out.append({**self._play_view(rows[path]), "pos": pos})
        return out, missing

    def _server_albums(self, albums: list) -> list[dict]:
        """A server's albums as tiles: ``local`` when the library has the album (its page and its own cover then)."""
        groups = self.db.library_view().groups
        out = []
        for a in albums:
            key = (library_browse.akey(a.get("artist")), library_browse.albkey(a.get("name")))
            local = groups.get(key)
            v = {"id": str(a.get("id") or ""), "title": a.get("name") or "", "artist": a.get("artist") or "",
                 "year": a.get("year"), "songs": a.get("songCount"), "play_count": a.get("playCount"),
                 "starred": bool(a.get("starred")), "local": bool(local), "cover_id": str(a.get("coverArt") or "")}
            if local:
                first = sorted(local, key=library_browse.disc_order)[:3]
                v["cover_paths"] = [r["path"] for r in first]
            out.append(v)
        return out

    @staticmethod
    def _count(n, default: int, top: int) -> int:
        try:
            return max(1, min(int(n), top))
        except (TypeError, ValueError):
            return default

    def player_shelf(self, kind: str, size=20, offset=0, genre: str = "", from_year=None, to_year=None,
                     user_id: int = 0) -> dict:
        """One of the server's album lists (getAlbumList2): newest, recent, frequent, highest, random, starred..."""
        from .player import ALBUM_LISTS
        if kind not in ALBUM_LISTS:
            raise OpsError("invalid_list", f"list must be one of: {', '.join(ALBUM_LISTS)}", 400)
        if kind == "byGenre" and not str(genre or "").strip():
            raise OpsError("invalid_list", "byGenre needs a genre", 400)
        years = []
        if kind == "byYear":
            try:
                years = [int(from_year), int(to_year)]
            except (TypeError, ValueError):
                raise OpsError("invalid_list", "byYear needs from and to years", 400) from None
        p = self._need_player(user_id)
        try:
            offset = max(0, int(offset or 0))
        except (TypeError, ValueError):
            offset = 0
        got = self._server_call(p.album_list, kind, self._count(size, 20, 500), offset, str(genre or "").strip(), *years)
        return {"type": kind, "albums": self._server_albums(got)}

    def player_server_album(self, album_id: str, user_id: int = 0) -> dict:
        """One server album and the library tracks it names (for an album the library does not hold as one)."""
        p = self._need_player(user_id)
        a = self._server_call(p.album, str(album_id or ""))
        if not a:
            raise _not_found("album")
        tracks, missing = self._server_tracks(p, a.get("song") or [])
        return {"album": self._server_albums([a])[0], "tracks": tracks, "missing": missing}

    def player_starred(self, user_id: int = 0) -> dict:
        """The account's favourites on the server: songs (as library tracks), albums and artists."""
        p = self._need_player(user_id)
        s = self._server_call(p.starred)
        tracks, missing = self._server_tracks(p, s["song"])
        have = self.db.library_view().by_artist
        artists = [{"id": str(a.get("id") or ""), "name": a.get("name") or "", "albums": a.get("albumCount"),
                    "local": library_browse.akey(a.get("name")) in have, "cover_id": str(a.get("coverArt") or "")}
                   for a in s["artist"]]
        return {"tracks": tracks, "missing": missing, "albums": self._server_albums(s["album"]), "artists": artists}

    def player_genres(self, user_id: int = 0) -> dict:
        p = self._need_player(user_id)
        got = self._server_call(p.genres)
        genres = [{"name": str(g.get("value") or g.get("name") or ""), "songs": g.get("songCount") or 0,
                   "albums": g.get("albumCount") or 0} for g in got]
        genres = [g for g in genres if g["name"]]
        genres.sort(key=lambda g: (-g["songs"], g["name"].casefold()))
        return {"genres": genres}

    def player_genre(self, name: str, n=200, offset=0, user_id: int = 0) -> dict:
        """A genre's songs on the server, as library tracks."""
        name = str(name or "").strip()
        if not name:
            raise OpsError("invalid_genre", "name a genre", 400)
        p = self._need_player(user_id)
        try:
            offset = max(0, int(offset or 0))
        except (TypeError, ValueError):
            offset = 0
        songs = self._server_call(p.songs_by_genre, name, self._count(n, 200, 500), offset)
        tracks, missing = self._server_tracks(p, songs)
        return {"genre": name, "tracks": tracks, "missing": missing}

    # The server's playlists. The ones the playlist mirror writes are its own (``managed``): edited here, the next
    # mirror would overwrite the change, so only the mirror edits them. Others' public playlists are read-only.
    def _playlist_view(self, p, pl: dict, managed: set, own: bool = True) -> dict:
        owner = str(pl.get("owner") or "")
        pid = str(pl.get("id") or "")
        return {"id": pid, "name": pl.get("name") or "", "songs": pl.get("songCount") or 0,
                "duration_s": pl.get("duration") or 0, "owner": owner, "public": bool(pl.get("public")),
                "comment": pl.get("comment") or "", "managed": pid in managed,
                "mine": own and (not p.user or not owner or owner == p.user), "cover_id": str(pl.get("coverArt") or ""),
                "changed": pl.get("changed")}

    def _managed_playlists(self) -> set:
        return {str(m["remote_id"]) for m in self.db.list_mirrors().values() if m.get("remote_id")}

    def player_playlists(self, user_id: int = 0) -> dict:
        p = self._need_player(user_id)
        managed = self._managed_playlists()
        own = self._own_player(user_id)
        lists = [self._playlist_view(p, pl, managed, own) for pl in self._server_call(p.playlists)]
        lists.sort(key=lambda x: (not x["mine"], x["name"].casefold()))
        return {"playlists": lists}

    def player_playlist(self, playlist_id: str, user_id: int = 0) -> dict:
        p = self._need_player(user_id)
        pl = self._server_call(p.playlist, str(playlist_id or ""))
        if not pl:
            raise _not_found("playlist")
        tracks, missing = self._server_tracks(p, pl.get("entry") or [])
        return {"playlist": self._playlist_view(p, pl, self._managed_playlists(), self._own_player(user_id)), "tracks": tracks, "missing": missing}

    def _song_ids(self, paths, user_id: int) -> tuple[list[str], int]:
        if not isinstance(paths, list) or len(paths) > 1000:
            raise OpsError("invalid_tracks", "tracks must be a list of at most 1000 library paths", 400)
        ids, missing = [], 0
        for path in paths:
            try:
                ids.append(self.player_song(str(path), user_id)["id"])
            except OpsError as exc:
                if exc.code == "subsonic_error":
                    raise
                missing += 1                                        # not in the library, or not on the server yet
        return ids, missing

    def _editable_playlist(self, p, playlist_id: str) -> dict:
        pl = self._server_call(p.playlist, str(playlist_id or ""))
        if not pl:
            raise _not_found("playlist")
        view = self._playlist_view(p, pl, self._managed_playlists())
        if view["managed"]:
            raise OpsError("playlist_managed", "this playlist mirrors a watched Spotify playlist: change it there", 409)
        if not view["mine"]:
            raise OpsError("playlist_not_yours", "only its owner can change this playlist", 403)
        return pl

    def player_playlist_create(self, name, paths, user_id: int = 0) -> dict:
        name = str(name or "").strip()
        if not name or len(name) > 200:
            raise OpsError("invalid_name", "give the playlist a name (at most 200 characters)", 400)
        p = self._need_own_player(user_id)
        ids, missing = self._song_ids(paths if paths is not None else [], user_id)
        pl = self._server_call(p.playlist_create, name, ids)
        return {"ok": True, "id": str(pl.get("id") or ""), "added": len(ids), "missing": missing}

    def player_playlist_update(self, playlist_id: str, name=None, add=None, remove=None, user_id: int = 0) -> dict:
        """Rename, append library tracks to, or take positions (as the server lists them) out of one playlist."""
        p = self._need_own_player(user_id)
        pl = self._editable_playlist(p, playlist_id)
        if name is not None:
            name = str(name).strip()
            if not name or len(name) > 200:
                raise OpsError("invalid_name", "give the playlist a name (at most 200 characters)", 400)
        ids, missing = self._song_ids(add, user_id) if add else ([], 0)
        size = len(pl.get("entry") or [])
        try:
            positions = sorted({int(i) for i in (remove or [])})
        except (TypeError, ValueError):
            raise OpsError("invalid_tracks", "remove must list positions in the playlist", 400) from None
        if any(not 0 <= i < size for i in positions):
            raise OpsError("invalid_tracks", "a position to remove is outside the playlist", 400)
        if name is None and not ids and not positions:
            return {"ok": True, "added": 0, "removed": 0, "missing": missing}
        self._server_call(p.playlist_update, str(playlist_id), name=name, add=ids, remove=positions)
        return {"ok": True, "added": len(ids), "removed": len(positions), "missing": missing}

    def player_playlist_delete(self, playlist_id: str, user_id: int = 0) -> dict:
        p = self._need_own_player(user_id)
        self._editable_playlist(p, playlist_id)
        self._server_call(p.playlist_delete, str(playlist_id))
        return {"ok": True}

    # Stars on albums and artists: the library names them by artist and title; the server is asked for its own id.
    def _server_item(self, p, kind: str, artist: str, album: str = "") -> dict:
        if kind == "album":
            found = self._server_call(p.find_album, artist, album)
        elif kind == "artist":
            found = self._server_call(p.find_artist, artist)
        else:
            raise OpsError("invalid_kind", "kind must be album or artist", 400)
        if not found:
            raise OpsError("not_on_server", f"the Subsonic server has no such {kind} (yet)", 404)
        return found

    def player_item_state(self, kind: str, artist: str, album: str = "", user_id: int = 0) -> dict:
        found = self._server_item(self._need_player(user_id), kind, str(artist or ""), str(album or ""))
        return {"id": str(found.get("id") or ""), "starred": bool(found.get("starred"))}

    def player_item_star(self, kind: str, artist: str, album: str, starred: bool, user_id: int = 0) -> dict:
        p = self._need_own_player(user_id)
        found = self._server_item(p, kind, str(artist or ""), str(album or ""))
        self._server_call(p.star_item, kind, str(found["id"]), bool(starred))
        return {"ok": True, "starred": bool(starred)}

    def player_cover(self, cover_id: str, size=0, user_id: int = 0) -> tuple[bytes, dict]:
        """The server's picture for a cover art id, and its headers."""
        try:
            size = max(0, min(int(size or 0), 1200))
        except (TypeError, ValueError):
            size = 0
        return self._server_call(self._need_player(user_id).cover, str(cover_id), size)

    # ── streaming quality, the server's play queue, more on artists and albums, the server's radio ──
    BOOKMARK_MIN_MS = 10 * 60_000          # tracks this long remember where you stopped (a mix, a talk, an audiobook)
    QUEUE_MAX = 1000

    def player_stream(self, path: str, bitrate=0, offset=0, user_id: int = 0) -> dict:
        """What a stream link is signed from: the song id, the stream settings and the track's loudness. ``bitrate``
        (kbit/s, 0 for the file as it is) transcodes; ``offset_seek`` says the server can start a transcode mid-track
        (seeking one then asks for a new link at that second). A long track also carries the account's bookmark."""
        from .player import BITRATES
        try:
            bitrate, offset = int(bitrate or 0), max(0, int(float(offset or 0)))
        except (TypeError, ValueError):
            raise OpsError("invalid_stream", "bitrate and offset must be numbers", 400) from None
        if bitrate not in BITRATES:
            raise OpsError("invalid_stream", f"bitrate must be one of {', '.join(map(str, BITRATES))}", 400)
        st = self.player_song_state(path, user_id)
        p = self._need_player(user_id)
        seek = bool(bitrate) and "transcodeOffset" in p.extensions()
        out = {"id": st["id"], "replay_gain": st["replay_gain"], "bitrate": bitrate, "offset": offset if seek else 0,
               "offset_seek": seek, "bookmark_ms": None}
        row = self.db.library_track(str(path or ""))
        if row and (row.get("duration_ms") or 0) >= self.BOOKMARK_MIN_MS:
            try:
                bm = next((b for b in (p.bookmarks() if self._own_player(user_id) else []) if str((b.get("entry") or {}).get("id") or "") == st["id"]), None)
                out["bookmark_ms"] = int(bm["position"]) if bm and bm.get("position") else None
            except (SubsonicError, TypeError, ValueError):
                pass
        return out

    def player_queue(self, user_id: int = 0) -> dict:
        """The play queue the server keeps for the account (another device's, or this one's), as library tracks:
        where it was and how far in. Songs that name none of our files are left out (and counted)."""
        p = self._need_player(user_id)
        try:
            q = self._server_call(p.play_queue) if self._own_player(user_id) else {}      # not someone else's
        except OpsError as exc:
            if exc.code != "not_found":
                raise
            q = {}                                               # no queue saved yet
        entries = q.get("entry") or []
        tracks, missing = self._server_tracks(p, entries)
        cur = str(q.get("current") or "")
        at = next((i for i, e in enumerate(entries) if str(e.get("id") or "") == cur), None)
        index = next((i for i, t in enumerate(tracks) if t["pos"] == at), None)
        return {"tracks": [{k: v for k, v in t.items() if k != "pos"} for t in tracks],
                "index": index if index is not None else (0 if tracks else -1),
                "position_ms": int(q.get("position") or 0) if index is not None else 0,
                "changed": q.get("changed"), "changed_by": str(q.get("changedBy") or ""), "missing": missing}

    def player_queue_save(self, paths, index=0, position_ms=0, user_id: int = 0) -> dict:
        """Keep this queue on the server, so another device (or another Subsonic app) can carry on with it."""
        if not isinstance(paths, list) or len(paths) > self.QUEUE_MAX:
            raise OpsError("invalid_tracks", f"the queue must be a list of at most {self.QUEUE_MAX} library paths", 400)
        try:
            index, position_ms = int(index), max(0, int(position_ms or 0))
        except (TypeError, ValueError):
            raise OpsError("invalid_tracks", "index and position must be numbers", 400) from None
        paths = [str(x) for x in paths]
        p = self._need_own_player(user_id)
        tags = self.db.library_tags(paths)
        ids = self._server_call(p.song_ids, {x: tags[x] for x in paths if x in tags})
        song_ids = [ids[x] for x in paths if x in ids]
        current = ids.get(paths[index]) if 0 <= index < len(paths) else None
        self._server_call(p.save_play_queue, song_ids, current, position_ms)
        return {"ok": True, "saved": len(song_ids), "missing": len(paths) - len(song_ids)}

    def player_artist_info(self, name: str, user_id: int = 0) -> dict:
        """What the server knows about an artist (from Last.fm, through it): a biography, artists like them (marked
        when the library has them) and their most played songs that the library holds."""
        p = self._need_player(user_id)
        found = self._server_item(p, "artist", str(name or ""))
        info = self._server_call(p.artist_info, str(found["id"]), 12)
        top, missing = self._server_tracks(p, self._server_call(p.top_songs, found.get("name") or str(name), 10))
        have = self.db.library_view().by_artist
        similar = [{"id": str(a.get("id") or ""), "name": a.get("name") or "",
                    "local": library_browse.akey(a.get("name")) in have} for a in info.get("similarArtist") or [] if a.get("name")]
        return {"id": str(found["id"]), "name": found.get("name") or str(name), "bio": _plain(info.get("biography")),
                "lastfm_url": info.get("lastFmUrl") or "", "musicbrainz_id": info.get("musicBrainzId") or "",
                "similar": similar, "top": [{k: v for k, v in t.items() if k != "pos"} for t in top], "top_missing": missing}

    def player_album_info(self, artist: str, album: str, user_id: int = 0) -> dict:
        p = self._need_player(user_id)
        found = self._server_item(p, "album", str(artist or ""), str(album or ""))
        info = self._server_call(p.album_info, str(found["id"]))
        return {"id": str(found["id"]), "notes": _plain(info.get("notes")), "lastfm_url": info.get("lastFmUrl") or "",
                "musicbrainz_id": info.get("musicBrainzId") or ""}

    def player_radio(self, path: str = "", artist: str = "", n=50, user_id: int = 0) -> dict:
        """The server's own radio (songs like a track, or like an artist, from Last.fm through it), as library tracks."""
        p = self._need_player(user_id)
        n = self._count(n, 50, 200)
        if path:
            sid = self.player_song(str(path), user_id)["id"]
            songs = self._server_call(p.similar_songs, sid, n)
        elif artist:
            found = self._server_item(p, "artist", str(artist))
            songs = self._server_call(p.similar_songs_by_artist, str(found["id"]), n)
        else:
            raise OpsError("invalid_radio", "name a track (path) or an artist", 400)
        tracks, missing = self._server_tracks(p, songs)
        return {"tracks": [{k: v for k, v in t.items() if k != "pos"} for t in tracks if t["path"] != path],
                "missing": missing}

    # ── others listening, downloads, shares, bookmarks, the scan, internet radio ──
    def player_now_playing(self, user_id: int = 0) -> dict:
        """What every account on the server is playing now (the library's track when it holds the song)."""
        p = self._need_player(user_id)
        out = []
        for e in self._server_call(p.now_playing):
            mine, _ = self._server_tracks(p, [e])
            v = {"user": str(e.get("username") or ""), "minutes_ago": e.get("minutesAgo") or 0,
                 "player": str(e.get("playerName") or ""), "title": e.get("title") or "", "artist": e.get("artist") or "",
                 "album": e.get("album") or "", "path": mine[0]["path"] if mine else None,
                 "cover_id": "" if mine else str(e.get("coverArt") or "")}
            if mine:
                v["cover_paths"] = [mine[0]["path"]]
            out.append(v)
        return {"playing": out}

    def player_download_id(self, path: str, user_id: int = 0) -> dict:
        """The song id a download link is signed for, and the file name the browser saves it as."""
        sid = self.player_song_state(str(path or ""), user_id)["id"]     # asks the server: the id must still be good
        return {"id": sid, "filename": str(path).rsplit("/", 1)[-1]}

    def player_open_download(self, song_id: str, user_id: int = 0):
        return self._server_call(self._need_player(user_id).open_download, str(song_id))

    @staticmethod
    def _share_view(s: dict, mine: bool = True) -> dict:
        entries = s.get("entry") or []
        first = entries[0] if entries else {}
        return {"id": str(s.get("id") or ""), "url": s.get("url") or "", "description": s.get("description") or "",
                "created": s.get("created"), "expires": s.get("expires"), "last_visited": s.get("lastVisited"),
                "visits": s.get("visitCount") or 0, "items": len(entries), "mine": mine,
                "title": first.get("album") if len(entries) > 1 and first.get("album") else first.get("title") or ""}

    def player_shares(self, user_id: int = 0) -> dict:
        p = self._need_player(user_id)
        own = self._own_player(user_id)
        return {"shares": [self._share_view(s, own and (not p.user or s.get("username") in (None, "", p.user)))
                           for s in self._server_call(p.shares)]}

    def player_share_create(self, kind: str, path: str = "", artist: str = "", album: str = "", playlist_id: str = "",
                            description: str = "", days=None, user_id: int = 0) -> dict:
        """A public link on the server for a track, an album or a playlist (the server must allow sharing)."""
        p = self._need_own_player(user_id)
        if kind == "track":
            ids = [self.player_song(str(path or ""), user_id)["id"]]
        elif kind == "album":
            ids = [str(self._server_item(p, "album", str(artist or ""), str(album or ""))["id"])]
        elif kind == "playlist" and str(playlist_id or "").strip():
            ids = [str(playlist_id).strip()]
        else:
            raise OpsError("invalid_share", "share a track (path), an album (artist and album) or a playlist", 400)
        expires = None
        if days not in (None, "", 0):
            try:
                days = int(days)
            except (TypeError, ValueError):
                days = 0
            if not 1 <= days <= 365:
                raise OpsError("invalid_share", "a link lasts 1 to 365 days (or leave it open)", 400)
            expires = int((time.time() + days * 86400) * 1000)
        try:
            share = self._server_call(p.share_create, ids, str(description or "").strip()[:200], expires)
        except OpsError:
            if p.can_share:
                raise
            raise OpsError("no_sharing", "your music server doesn't let apps make shared links, or they are turned off there", 409) from None
        if not share:
            raise OpsError("subsonic_error", "the server made no share (is sharing turned on there?)", 502)
        return {"ok": True, "share": self._share_view(share)}

    def player_share_delete(self, share_id: str, user_id: int = 0) -> dict:
        self._server_call(self._need_own_player(user_id).share_delete, str(share_id))
        return {"ok": True}

    def player_bookmark(self, path: str, position_ms, user_id: int = 0) -> dict:
        """Remember where a long track stopped (0 forgets it: the track was played to the end)."""
        try:
            position_ms = max(0, int(position_ms or 0))
        except (TypeError, ValueError):
            raise OpsError("invalid_position", "position must be a number of milliseconds", 400) from None
        p = self._need_own_player(user_id)
        sid = self.player_song(str(path or ""), user_id)["id"]
        if position_ms:
            self._server_call(p.bookmark_set, sid, position_ms)
        else:
            try:
                self._server_call(p.bookmark_delete, sid)
            except OpsError as exc:
                if exc.code != "not_found":
                    raise
        return {"ok": True, "position_ms": position_ms}

    def player_server(self, user_id: int = 0) -> dict:
        """The music server itself: what it supports, and its library scan."""
        p = self._need_player(user_id)
        try:
            sc = p.scan_status()
            scan = {"scanning": bool(sc.get("scanning")), "count": sc.get("count"), "folders": sc.get("folderCount"),
                    "last_scan": sc.get("lastScan")}
        except SubsonicError:
            scan = None
        return {"server": p.label, "extensions": sorted(p.extensions()), "scan": scan}

    def player_stations(self, user_id: int = 0) -> dict:
        p = self._need_player(user_id)
        return {"stations": [{"id": str(r.get("id") or ""), "name": r.get("name") or "", "stream_url": r.get("streamUrl") or "",
                              "homepage": r.get("homePageUrl") or ""}
                             for r in self._server_call(p.radio_stations) if r.get("streamUrl")]}

    # ── activity (the always-visible tray) ────────────────────────────────────
    def activity(self) -> dict:
        active = self.db.get_active_grabs()
        recent = [i for i in self.db.get_grab_history(limit=12)]
        return {"active": [i for i in active if i["status"] != "awaiting_user"],
                "inbox": sum(1 for i in active if i["status"] == "awaiting_user"),
                "recent": [{k: i.get(k) for k in ("id", "status", "title", "artist", "updated_at", "error")}
                           for i in recent],
                "counts": self.db.get_queue_counts()}
