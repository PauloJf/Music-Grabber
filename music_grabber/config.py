"""Configuration: version discovery, env → config table, settings.json overrides.

Env var names match BPM Tagger's grabber settings where the meaning is unchanged, so
an existing compose block can be copied over (docs/plans/extraction.md §1.4).
"""

import json
import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)


def _read_version() -> str:
    """VERSION lives at the repo root (and next to the package in the image)."""
    here = Path(__file__).resolve().parent
    for candidate in (here.parent / "VERSION", here / "VERSION"):
        try:
            return candidate.read_text(encoding="utf-8").strip() or "0.0.0"
        except OSError:
            continue
    return "0.0.0"


__version__ = _read_version()

# Secrets that are only ever read from the environment (never written to settings.json). The Spotify app, the
# Deezer ARL and the BPM Tagger link key may also be set in Settings (kept in settings.json, 0600, masked).
ENV_ONLY_KEYS = ("library_api_key", "library_pass",
                 "bpm_tagger_password", "mediarium_api_key", "navidrome_pass", "api_token")

# Keys that carry credentials: masked in any API/CLI output.
SECRET_KEYS = ("spotify_client_secret", "deezer_arl", "library_api_key", "library_pass",
               "bpm_tagger_password", "bpm_tagger_api_key", "mediarium_api_key", "navidrome_pass",
               "api_token", "ntfy_topic")


def _bool(name: str, default: str = "false") -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes", "on")


def _split_list(raw: str) -> list[str]:
    return [p.strip() for p in raw.replace("\n", ",").split(",") if p.strip()]


def build_config() -> dict:
    data_dir = os.environ.get("DATA_DIR", "/data")
    return {
        # Where grabbed files are filed (BPM Tagger's MUSIC_DIR meaning).
        "music_dir":             os.environ.get("MUSIC_DIR", "/music"),
        # What the filesystem library index scans for "do we already have it?".
        # Defaults to music_dir; point it at a parent when you file into a subfolder.
        "library_dir":           os.environ.get("LIBRARY_DIR") or os.environ.get("MUSIC_DIR", "/music"),
        "db_path":               os.environ.get("DB_PATH", os.path.join(data_dir, "music_grabber.db")),
        "log_level":             os.environ.get("LOG_LEVEL", "INFO").upper(),

        # Library index: what the library already has (docs/plans/extraction.md §2.1).
        #   filesystem   scan LIBRARY_DIR (standalone)
        #   opensubsonic ask BPM Tagger's Subsonic API (SUBSONIC_ENABLED there) or Navidrome
        "library_index":         os.environ.get("LIBRARY_INDEX", "filesystem").strip().lower(),
        "library_url":           os.environ.get("LIBRARY_URL", ""),
        "library_api_key":       os.environ.get("LIBRARY_API_KEY", ""),
        "library_user":          os.environ.get("LIBRARY_USER", ""),
        "library_pass":          os.environ.get("LIBRARY_PASS", ""),

        # Post-download analysis (§2.2):
        #   none    standalone: file under MUSIC_DIR, no BPM
        #   intake  file into INTAKE_DIR; BPM Tagger's watcher tags it
        #   api     intake + a coalesced scan request to BPM Tagger's HTTP API
        "analysis":              os.environ.get("ANALYSIS", "none").strip().lower(),
        "intake_dir":            os.environ.get("INTAKE_DIR", ""),
        "analysis_wait_seconds": float(os.environ.get("ANALYSIS_WAIT_SECONDS", "0")),
        "bpm_tagger_url":        os.environ.get("BPM_TAGGER_URL", ""),
        "bpm_tagger_username":   os.environ.get("BPM_TAGGER_USERNAME", ""),
        "bpm_tagger_password":   os.environ.get("BPM_TAGGER_PASSWORD", ""),
        # Account link (tagger_link.py): an API key with BPM Tagger's ingest scope. With BPM_TAGGER_URL it
        # adds what a linked account queues to that account's BPM Tagger library.
        "bpm_tagger_api_key":    os.environ.get("BPM_TAGGER_API_KEY", ""),

        # Post-import hooks (§2.4): comma list of mediarium, navidrome. Off by default.
        "post_import_hooks":     [h.lower() for h in _split_list(os.environ.get("POST_IMPORT_HOOKS", ""))],
        "mediarium_url":         os.environ.get("MEDIARIUM_URL", ""),
        "mediarium_api_key":     os.environ.get("MEDIARIUM_API_KEY", ""),
        "mediarium_api_key_header": os.environ.get("MEDIARIUM_API_KEY_HEADER", "X-Api-Key"),
        "navidrome_url":         os.environ.get("NAVIDROME_URL", ""),
        "navidrome_user":        os.environ.get("NAVIDROME_USER", ""),
        "navidrome_pass":        os.environ.get("NAVIDROME_PASS", ""),
        # Navidrome playlist mirror (Q5): off unless PLAYLIST_MIRROR=navidrome; reuses NAVIDROME_*.
        "playlist_mirror":       os.environ.get("PLAYLIST_MIRROR", "").strip().lower(),
        "mirror_prefix":         os.environ.get("MIRROR_PREFIX", "Spotify: "),
        "hook_debounce_seconds": float(os.environ.get("HOOK_DEBOUNCE_SECONDS", "45")),
        "hook_max_wait_seconds": float(os.environ.get("HOOK_MAX_WAIT_SECONDS", "600")),
        "hook_min_interval_seconds": float(os.environ.get("HOOK_MIN_INTERVAL_SECONDS", "60")),

        # Headless API (Phase 3). Off unless API_TOKEN is set. Bearer-token auth.
        "api_token":             os.environ.get("API_TOKEN", ""),
        "api_host":              os.environ.get("API_HOST", "127.0.0.1"),
        "api_port":              int(os.environ.get("API_PORT", "8099")),
        # Where the built web UI lives (default: frontend/dist next to the package).
        "ui_dir":                os.environ.get("UI_DIR", ""),

        # Spotify (Authorization Code flow; refresh token lives in the DB).
        "spotify_client_id":     os.environ.get("SPOTIFY_CLIENT_ID", ""),
        "spotify_client_secret": os.environ.get("SPOTIFY_CLIENT_SECRET", ""),
        "spotify_redirect_uri":  os.environ.get("SPOTIFY_REDIRECT_URI", ""),
        "spotify_sync_minutes":  int(os.environ.get("SPOTIFY_SYNC_MINUTES", "30")),
        # Playlists to watch: URLs, URIs or ids, comma/newline separated. Upserted at start.
        "watch_playlists":       _split_list(os.environ.get("WATCH_PLAYLISTS", "")),

        # Providers / pipeline.
        "deezer_arl":            os.environ.get("DEEZER_ARL", ""),
        "deezer_quality":        os.environ.get("DEEZER_QUALITY", "MP3_128"),
        "provider_order":        os.environ.get("PROVIDER_ORDER", "deezer,ytdlp"),
        "output_format":         os.environ.get("OUTPUT_FORMAT", "mp3-128"),
        "path_template":         os.environ.get(
            "PATH_TEMPLATE", "{AlbumArtist}/{Album}/{TrackNo:02d} - {Title}.{ext}"),
        "grab_workers":          int(os.environ.get("GRAB_WORKERS", "1")),
        "grab_dry_run":          _bool("GRAB_DRY_RUN"),
        "auto_accept_threshold": float(os.environ.get("AUTO_ACCEPT_THRESHOLD", "0.85")),
        "ask_threshold":         float(os.environ.get("ASK_THRESHOLD", "0.55")),
        "lyrics_enabled":        _bool("LYRICS_ENABLED"),
        # Write the Spotify track id into grabbed files (never into existing ones).
        "write_spotify_id_tag":  _bool("WRITE_SPOTIFY_ID_TAG", "true"),
        # Fill a download's missing tags (track number, year, ISRC, genre...) from Deezer's catalogue.
        "fill_metadata":         _bool("FILL_METADATA", "true"),

        # Which catalogue to browse: auto (Deezer while it answers, then MusicBrainz/ListenBrainz/iTunes) | deezer | open.
        "catalog":               os.environ.get("CATALOG", "auto").strip().lower() or "auto",
        "itunes_country":        os.environ.get("ITUNES_COUNTRY", "US"),

        # New releases from artists you own or follow (off by default; see "catalog").
        "releases_enabled":      _bool("RELEASES_ENABLED"),
        "releases_refresh_hours": float(os.environ.get("RELEASES_REFRESH_HOURS", "24")),
        # Part of the same feature: "albums you are missing" from artists you own (can be switched off in Settings).
        "suggest_gaps":          _bool("SUGGEST_GAPS", "true"),
        # One ntfy ping when new releases from your artists turn up (needs NTFY_URL/NTFY_TOPIC).
        "releases_notify":       _bool("RELEASES_NOTIFY"),
        "suggest_artists":       _bool("SUGGEST_ARTISTS", "true"),
        "suggest_songs":         _bool("SUGGEST_SONGS", "true"),
        # Weigh suggestions by what each account played lately (its ListenBrainz name, else its Navidrome login).
        "suggest_plays":         _bool("SUGGEST_PLAYS", "true"),
        # Read starred songs from the library server (LIBRARY_INDEX=opensubsonic) to weight your taste.
        "suggest_stars":         _bool("SUGGEST_STARS", "true"),

        # Notifications.
        "ntfy_url":              os.environ.get("NTFY_URL", ""),
        "ntfy_topic":            os.environ.get("NTFY_TOPIC", ""),
        # A ping per finished track is noisy for a big playlist; ambiguity, failures and
        # credential problems always ping.
        "ntfy_notify_done":      _bool("NTFY_NOTIFY_DONE", "true"),
        "ui_public_url":         os.environ.get("UI_PUBLIC_URL", ""),
    }


def settings_file_path(db_path: str) -> str:
    return str(Path(db_path).parent / "settings.json")


def load_settings_override(config: dict) -> dict:
    """Merge persisted settings.json overrides into config (overwrites env values)."""
    path = settings_file_path(config["db_path"])
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            for key in ENV_ONLY_KEYS:
                data.pop(key, None)
            config.update(data)
        except Exception as exc:
            log.warning("Could not load settings override: %s", exc)
    return config


def save_settings(settings_path: str, updates: dict) -> None:
    """Merge updates into settings.json (creating it if absent). A value of ``None``
    removes the key. Kept at 0600: it can hold the Deezer ARL."""
    existing = {}
    if os.path.isfile(settings_path):
        try:
            with open(settings_path, encoding="utf-8") as f:
                existing = json.load(f)
        except Exception:
            pass
    for key, val in updates.items():
        if key in ENV_ONLY_KEYS:
            continue
        if val is None:
            existing.pop(key, None)
        else:
            existing[key] = val
    os.makedirs(os.path.dirname(os.path.abspath(settings_path)), exist_ok=True)
    fd = os.open(settings_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(existing, f, indent=2)
    try:
        os.chmod(settings_path, 0o600)
    except OSError:
        pass


def masked(config: dict) -> dict:
    """A copy of config that is safe to print or return over an API."""
    return {k: ("********" if (k in SECRET_KEYS and v) else v) for k, v in config.items()}
