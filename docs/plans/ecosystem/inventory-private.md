# Ecosystem inventory: Music Grabber file references (private annex)

Annex to BPM Tagger's public `docs/plans/ecosystem/inventory.md` (audit of 2026-11-10, v1.6.0,
`1798426`). Kept here because the BPM Tagger repo is public.

| Area | Where |
|---|---|
| Accounts | `users` / `sessions` (`music_grabber/db/base.py:191,202`), roles `admin` / `user` and scrypt (`accounts.py:16-29`), `API_TOKEN` as admin principal (`api/__init__.py:27,102,131`), `SESSION_DAYS=14` (`ops.py:38`) |
| Scoped keys | `api_keys` (`db/base.py:285`), scopes `browse, request, library, suggestions, stats` (`ops.py:40`), v1-only (`api/__init__.py:139,185`) |
| Per-user data | `artist_prefs` (`db/base.py:340`), `item_dismissals` (`:397`); queue `requested_by` / `source_ref` / `requested_for` (`:297`). Global: playlists (`:70`), `oauth_tokens` (`:182`) |
| Integration API | `/api/v1` search / artist / album / requests / suggestions / releases / stats / library/has (`api/__init__.py:303-353`); prose contract `README.md:204-227`; **no schema file** |
| Pipeline | `SpotifySync` (`sync_engine.py:21`, tick `:47-59`), `GrabPipeline.process_item` (`worker.py:196`), `GrabPool` 2 s poll (`worker.py:449,490`), providers (`providers/deezer.py:43`, `providers/ytdlp.py:19`), states (`db/constants.py:5-7`) |
| One-click | `Ops.browse_queue` / `browse_queue_album` (`ops.py:926,960`), request view (`ops.py:1052-1071`) |
| Discovery | `ReleaseTracker` (`releases.py:46`, cadence `:298-308`, thresholds `:30-31`, stars via `getStarred2` `:259`, ntfy `:150`), `suggest.gaps` / `suggest.artists` (`suggest.py:48,75`) |
| Library knowledge | `LibrarySource` (`library.py:53`), `FilesystemSource` (`:158`), `OpenSubsonicSource` (`library_opensubsonic.py:56`, `search3` `:90`, album walk `:106-112`), `LibraryIndex` (`library.py:186`); refresh is polling only (`sync_engine.py:76`, `analysis_watch.py:52-64`) |
| Analysis port | `NoAnalysis` / `IntakeFolderAnalysis` / `ApiAnalysis` (`analysis.py:57,146,236`; `ApiAnalysis` logs in with BPM Tagger's admin password, `:214`), `AnalysisWatcher` 60 s (`analysis_watch.py:21`), `Coalescer` (`coalesce.py:28`), hooks (`hooks.py:64,126,170`) |
| Playlist mirror | `PlaylistMirror` (`mirror.py:111`, marker `:39`, matching `:53`, Subsonic calls `:177-313`), `wiring.build_mirror` (`wiring.py:58`) |
| Frontend | routes `frontend/src/App.tsx:33-52`, nav `components/Layout.tsx:9-13`, token in `sessionStorage` (`lib/api.ts:4,15`). **Assumes `/`**: no router basename (`main.tsx:21`), no Vite `base`, absolute `/api/...` fetches, root-served assets (`api/__init__.py:674-694`), signed URLs built as `/api/...` (`:418,637`) |
| Deployment | `docker-compose.yml`, `docs/compose/{standalone,with-bpm-tagger,full-stack}.yml`, `Dockerfile:41`, `/healthz` (`api/__init__.py:195`), no `HEALTHCHECK` |
| Twins | `text.py` (pinned, `tests/test_text_golden.py`), `matching.py` (`:81`, not pinned), `lrclib.py`, `notify.py`, `deezer_catalog.py`, `ratelimit.py`, `path_template.py`, `tagging.py` |

Stale: `CLAUDE.md` says the design tokens share BPM Tagger's names; they do not
(`frontend/src/styles/design-system.css:4-13`). `integration-and-suggestions.md` still says "no
code yet" and lists Q7-Q10 as open although the assumptions were built.
