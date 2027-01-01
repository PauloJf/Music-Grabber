# Referência técnica

The technical description that was in `CLAUDE.md` until 2027-01-01, with outdated points corrected. The rules are in `CLAUDE.md`; where they differ, those win. "This file" below means this description.

## Identity

| Field | Value |
|---|---|
| Name | Music Grabber |
| Version | see `VERSION` (single source of truth) |
| Repo | `PauloJf/Music-Grabber` (**private**; never make it public) |
| Image | `gatoserio/music-grabber`, published to Docker Hub by `docker-publish.yml` **when a GitHub release is published** (or a confirmed manual run) |
| Licence | AGPL-3.0-or-later (same as BPM Tagger) |
| Git identity | `Paulo <PauloJf@users.noreply.github.com>` (GitHub rejects pushes that expose the account's private email address, error GH007) |

## What it is

A standalone, optional companion to a Navidrome library: watches your Spotify playlists,
reconciles them against what the library already has (ISRC, then a fuzzy score), downloads
the missing tracks (Deezer via your own ARL, then yt-dlp), transcodes to one format, tags,
and files them with a path template. Extracted from BPM Tagger; the plan and the reasoning
live in `docs/plans/extraction.md`, the origin in `docs/provenance.md`.

## Hard rules

- **Never import BPM Tagger** (or any detector: librosa, essentia, numpy). Coupling is HTTP
  and/or the shared music folder, never a shared DB or Python imports.
  `tests/test_isolation.py` enforces it.
- **No real network in tests**, no credentials anywhere in the repo. `tests/conftest.py`
  fails any non-loopback connection. Mock Spotify, Deezer, yt-dlp, Mediarium, ntfy.
- **An image is published only from a GitHub release** (tag `v<VERSION>`) or a typed-confirmation
  manual run of `docker-publish.yml`; never from a push, a plain tag, a schedule or a PR (guarded by
  `tests/test_workflows.py`). Don't create releases or the Docker Hub secrets from here.
- Don't touch the BPM Tagger repo from here. Its own grabber has already been removed.
- Secrets (`SPOTIFY_CLIENT_SECRET`, `DEEZER_ARL`, `BPM_TAGGER_API_KEY`) are never logged, never echoed.
  Those three (and `SPOTIFY_CLIENT_ID`, `BPM_TAGGER_URL`) may be set in Settings and kept in
  `settings.json` (0600), masked in every response; every other secret, `API_TOKEN` included, is
  env-only (`ENV_ONLY_KEYS`).

## Layout

| Path | Purpose |
|---|---|
| `music_grabber/main.py` | entry point: `run` (engine + API), `spotify-login`, `version`; everything else goes to `cli.py` |
| `music_grabber/ops.py` | `Ops`: every operation as a plain method returning JSON-able dicts; `OpsError` codes. The API and CLI are thin shells over it, so add behaviour here first |
| `music_grabber/cli.py`, `remote.py` | argparse CLI; `RemoteOps` mirrors `Ops` over HTTP for `--remote` |
| `music_grabber/api/` | the only package that imports Flask: bearer JSON API (API_TOKEN or a user session token) + OAuth `/callback` |
| `music_grabber/accounts.py`, `totp.py`, `db/users.py` | scrypt hashing and username/password rules; two-step sign-in codes (TOTP) and recovery codes; `users` + `sessions` + `user_totp` tables (session tokens and recovery codes stored hashed). Account logic lives in `Ops` |
| `music_grabber/urls.py` | which machine an address really names, as `requests` reads it: check addresses with this, never `urlsplit` alone |
| `music_grabber/importer.py` | one-way, read-only import of BPM Tagger `grab_*` data |
| `music_grabber/config.py` | env to config, `settings.json` overrides, `__version__` |
| `music_grabber/db/` | own SQLite schema; mixins: `queue`, `playlists`, `ledger`, `library` (index cache) |
| `music_grabber/sync_engine.py` | `SpotifySync` thread + `GrabberService` |
| `music_grabber/worker.py` | `GrabPipeline` (search, score, download, transcode, tag, place, ledger), `GrabPool` |
| `music_grabber/library.py` | `LibrarySource` port, `FilesystemSource`, `LibraryIndex` |
| `music_grabber/library_opensubsonic.py`, `subsonic.py` | OpenSubsonic `LibrarySource` (BPM Tagger / Navidrome) and its tiny client |
| `music_grabber/library_browse.py` | browsing by artist and album; `View` is the whole library grouped once, kept by `db.library_view()` until the `library_revision` counter moves (every write to `library_tracks` must bump it). Its rows are shared: never modify them |
| `music_grabber/analysis.py` | `PostDownloadAnalysis` port: `NoAnalysis`, `IntakeFolderAnalysis`, `ApiAnalysis` |
| `music_grabber/coalesce.py`, `hooks.py` | debounce/max-wait/min-interval `Coalescer`; Mediarium + Navidrome post-import hooks |
| `music_grabber/wiring.py` | config to source/analysis, `ConfigError` |
| `music_grabber/matching.py`, `text.py` | scoring and normalizers (`text.py` is a pinned duplicate of BPM Tagger's) |
| `music_grabber/suggest.py`, `taste.py`, `releases.py` | suggestions: `taste.py` turns plays and likes into a score per artist, `suggest.py` reads the cache (no network), the `ReleaseTracker` pass in `releases.py` fills it from Deezer, ListenBrainz and the music server |
| `music_grabber/wrapped.py`, `weekly.py` | Wrapped (a year) and the Me page's weeks, both computed from the ListenBrainz listens cached in `db/wrapped.py`; `WrappedService` does the fetching for both |
| `music_grabber/catalog.py` | `Catalog`: which catalogue answers (Deezer or the open one), id translation, noticing that Deezer has closed. Browse, releases, fill and enqueue ask this, never `deezer_catalog.py` directly |
| `music_grabber/open_catalog.py`, `itunes.py`, `musicbrainz.py`, `listenbrainz.py` | the catalogue without Deezer, in `deezer_catalog.py`'s shapes. Ids live in the same `dz_*` fields: a number is Deezer's, a UUID MusicBrainz's, `it...` iTunes's |
| `music_grabber/id_bridge.py`, `db/catalog_ids.py` | saves MusicBrainz ids and ISRCs beside Deezer ids, and moves artists over once Deezer is closed |
| `music_grabber/metadata_fill.py` | `DeezerFill` / `OpenFill`: fills a queue item's blank tags (and genre) from the catalogue before the download (`FILL_METADATA`) |
| `music_grabber/providers/` | Deezer (streamrip) and yt-dlp, lazily imported |
| `music_grabber/preview_clips.py` | 30 s YouTube preview clips for Inbox candidates: yt-dlp + ffmpeg, a small cache under the data folder, HMAC-signed short-lived URLs (`GET /api/clips/<name>` is the one open route besides auth) |
| `music_grabber/spotify.py` | Spotify Web API client (Authorization Code flow) |
| `frontend/` | the web UI: Vite + React 18 + TS + react-query + Tailwind (utilities only, preflight off) + `src/styles/design-system.css`. **Read `docs/ui.md` before changing it**: what each colour means, which component to use, the words; `styles/framework.test.ts` enforces part of it. Talks only to `/api`; `npm run typecheck|test|build` |
| `tests/` | pytest; `audio_fixtures.py` builds tiny valid audio with no audio libraries; `fake_servers.py` is a loopback fake peer + a manual clock for timer tests |

## Commands

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pip install -r requirements-pillow.txt   # a current Pillow over streamrip's pin (pip prints a conflict note: expected)
ruff check .
pytest -q
python -m music_grabber version

# frontend (the web UI)
cd frontend && npm ci && npm run typecheck && npm test && npm run build
```

## Conventions

- Match the surrounding code: compact guards are fine (ruff ignores E701/E702/E731).
- New behaviour gets a test; new env var gets a line in `docker-compose.yml`, `.env.example`
  and the README.
- Update `CHANGELOG.md` with every user-visible change; CI fails if `VERSION` has no section.
- Bump `VERSION` only for a release; it is not an automatic publish trigger here.
- One branch and PR per phase of `docs/plans/extraction.md` section 6; open questions go in
  the PR description.
