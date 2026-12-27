"""GrabWorker: the download → transcode → tag → place pipeline.

One GrabPipeline runs a claimed queue item end to end; GrabPool runs N worker threads
that claim pending items via DB CAS. Auto-accept (score ≥ threshold or ISRC) downloads
immediately; ambiguous/failed matches route to awaiting_user for the inbox.

BPM analysis is not done here (docs/plans/extraction.md §2.2): the finished file is
placed atomically, recorded in the ledger, and handed to the configured
``PostDownloadAnalysis``. Nothing touches the file after placement, so a BPM Tagger
watcher that picks it up sees a stable file.
"""

import logging
import os
import shutil
import tempfile
import threading
import time
from pathlib import PurePosixPath

from .analysis import NoAnalysis, PlacedFile
from .library import file_token
from .lrclib import fetch_lyrics
from .lyrics import write_lyrics
from .path_template import render, unique_path
from .catalog import Catalog
from .providers import build_providers
from .providers.base import ProviderAuthError, ProviderCandidate, TrackMeta, exc_text
from . import metadata_fill
from .tagging import embed_cover, fetch_cover, write_track_tags
from .text import normalize_artist, normalize_title
from .matching import score
from .transcode import profile_ext, transcode

log = logging.getLogger(__name__)

# Serializes unique_path + os.replace so two workers can't pick the same final path.
_PLACE_LOCK = threading.Lock()


def _meta_from_item(item: dict) -> dict:
    return {k: item.get(k) for k in ("title", "artist", "album", "album_artist",
                                     "duration_ms", "isrc", "track_no", "disc_no",
                                     "year", "cover_url", "spotify_track_id", "genre")}


class GrabCancelled(Exception):
    """The item was cancelled while a worker was on it."""


class GrabPipeline:
    # A rejected credential (expired Deezer ARL) pings ntfy at most this often
    # per provider instance; saving new credentials rebuilds the providers, so a
    # fresh ARL that also fails alerts again straight away.
    AUTH_ALERT_INTERVAL = 6 * 3600

    def __init__(self, config, db, providers=None, notifier=None, analysis=None, on_placed=None,
                 metadata_fill=None):
        self.config = config
        self.db = db
        self.providers = providers if providers is not None else build_providers(config)
        self.notifier = notifier
        self.auto_accept = float(config.get("auto_accept_threshold", 0.85))
        self.ask = float(config.get("ask_threshold", 0.55))
        self.output_format = config.get("output_format", "mp3-320")
        self.path_template = config.get("path_template", "{AlbumArtist}/{Album}/{TrackNo:02d} - {Title}.{ext}")
        self.analysis = analysis if analysis is not None else NoAnalysis()
        self.dest_root = self.analysis.destination_root(config)
        # The ledger's rel_path is relative to the library root (not the filing root), so
        # it stays the same whichever analysis mode, and intake subfolder, filed the file.
        self.library_root = config.get("library_dir") or config["music_dir"]
        # Callbacks fired after a file is placed and recorded (post-import hooks).
        # Each is wrapped: a hook can never fail a finished grab.
        self.on_placed = list(on_placed or [])
        self.dry_run = bool(config.get("grab_dry_run", False))
        self.grab_tmp = os.path.join(os.path.dirname(os.path.abspath(config["db_path"])), "grab_tmp")
        self.busy: set[int] = set()         # items a worker is on right now, cancelled ones included until it notices
        self._auth_lock = threading.Lock()  # GrabPool threads share one pipeline
        self._spotify = None  # lazy SpotifyClient for ISRC backfill (shares its token cache)
        self._spotify_lock = threading.Lock()
        # Fills a queue item's blank tags from Deezer before the download (FILL_METADATA, read
        # live). Built on first use; tests pass a fake.
        self._metadata_fill = metadata_fill      # injected (tests); else one per catalogue, made when first needed
        self._fillers: dict = {}
        self._fill_lock = threading.Lock()

    def reload_settings(self) -> None:
        """Re-read the settings that can change at runtime (providers, thresholds, output
        format, path template, dry run). The config dict is shared, so lyrics and the rest
        are read live; ``analysis`` and ``library`` wiring need a restart."""
        c = self.config
        self.providers = build_providers(c)
        self.auto_accept = float(c.get("auto_accept_threshold", 0.85))
        self.ask = float(c.get("ask_threshold", 0.55))
        self.output_format = c.get("output_format", "mp3-320")
        self.path_template = c.get("path_template", self.path_template)
        self.dry_run = bool(c.get("grab_dry_run", False))

    def _fill_metadata(self, item: dict) -> None:
        """Fill the item's blank tags from the catalogue (see metadata_fill). Best effort:
        a failure or an unknown song leaves the item as it was. What changed is saved on the
        item (so a retry or an Inbox choice starts from it) and noted in its history."""
        if not self.config.get("fill_metadata") or not metadata_fill.missing(item):
            return
        with self._fill_lock:
            filler = self._metadata_fill
            if filler is None:
                kind = metadata_fill.OpenFill if Catalog(self.config, self.db).open_now() else metadata_fill.DeezerFill
                filler = self._fillers.get(kind) or self._fillers.setdefault(kind, kind())
        source = getattr(filler, "source", "Deezer")
        try:
            changes = filler.fill(item)
        except Exception as exc:
            log.info("Tag fill skipped for item %s: %s", item.get("id"), type(exc).__name__)
            self.db.add_grab_event(item["id"], "info", f"missing tags not filled: {source} did not answer")
            return
        if not changes:
            return
        before = f"{item.get('artist') or ''} – {item.get('title') or ''}"
        item.update(changes)
        self.db.update_grab(item["id"], **changes)
        if "title" in changes or "artist" in changes:
            self.db.add_grab_event(item["id"], "info",
                                   f"matched on {source} as {item.get('artist')} – {item.get('title')} (was {before})")
        filled = {k: v for k, v in changes.items() if k not in ("title", "artist")}
        if filled:
            self.db.add_grab_event(item["id"], "info", f"filled from {source}: {metadata_fill.describe(filled)}")

    def _provider(self, name):
        return next((p for p in self.providers if p.name == name), None)

    def _backfill_isrc(self, item: dict) -> None:
        """Ask Spotify for the ISRC of a queue item that synced without one, so the
        Deezer lookup (and the exact-match score) can use it. Best effort: any
        failure just leaves the item as it was."""
        if (item.get("isrc") or "").strip() or not item.get("spotify_track_id"):
            return
        try:
            with self._spotify_lock:
                if self._spotify is None:
                    from .spotify import SpotifyClient
                    self._spotify = SpotifyClient(self.config, self.db)
                client = self._spotify
            if not client.is_connected():
                return
            isrc = client.get_track_isrc(item["spotify_track_id"])
        except Exception as exc:
            log.warning("Spotify ISRC backfill failed for item %s: %s", item.get("id"), exc_text(exc))
            return
        if isrc:
            item["isrc"] = isrc
            self.db.update_grab(item["id"], isrc=isrc)
            self.db.add_grab_event(item["id"], "info", f"ISRC {isrc} fetched from Spotify")

    def _candidate_from_row(self, row: dict) -> ProviderCandidate:
        return ProviderCandidate(
            provider=row.get("provider") or "", provider_track_id=row.get("provider_track_id") or "",
            title=row.get("title") or "", artist=row.get("artist") or "",
            album=row.get("album") or "", duration_ms=row.get("duration_ms"),
            isrc=row.get("isrc") or "", quality=row.get("quality") or "",
            url=row.get("url") or "", cover_url=row.get("cover_url") or "")

    def _search_and_score(self, search_meta: TrackMeta, score_meta: TrackMeta,
                          item_id=None, asked: set | None = None) -> list:
        """Search using `search_meta` (may be a user override), score every
        candidate against `score_meta` (always the real track). ``asked`` holds the names of
        the providers that need no asking (again); the ones asked now are added to it."""
        found = []
        notes = []
        asked = set() if asked is None else asked
        for provider in self.providers:
            if provider.name in asked:
                continue
            asked.add(provider.name)
            try:
                cands = provider.search(search_meta, limit=8)
            except ProviderAuthError as exc:
                self._auth_failed(item_id, provider, exc)
                continue
            except Exception as exc:
                log.warning("Provider %s search failed: %s", provider.name, exc_text(exc))
                continue
            if getattr(cands, "note", ""):
                notes.append(cands.note)
            for c in cands:
                s, br = score(score_meta.as_match(), c.as_match())
                if provider.name == "ytdlp" and not c.is_topic:
                    s = max(0.0, s - 0.10)
                    br["yt_channel_penalty"] = 0.10
                c.score, c.score_breakdown = s, br
                found.append(c)
            # If a provider already yields an auto-accept, don't query the rest.
            if found and max(c.score for c in found) >= self.auto_accept:
                break
        self._rank(found)
        if item_id is not None:
            note = "; ".join(notes)
            self.db.update_grab(item_id, note=note)  # also clears a stale note on a re-search
            if note:
                self.db.add_grab_event(item_id, "note", note)
        return found

    @staticmethod
    def _rank(found: list) -> list:
        found.sort(key=lambda c: c.score, reverse=True)
        for i, c in enumerate(found):
            c.rank = i
        return found

    PROGRESS_EVERY = 1.0                      # seconds between progress writes: providers report every few kilobytes

    def _progress(self, item_id):
        """A progress callback that keeps the queue row fresh without a database write per network chunk."""
        last = [float("-inf")]

        def report(fraction):
            now = time.monotonic()
            if fraction >= 1 or now - last[0] >= self.PROGRESS_EVERY:
                last[0] = now
                self._stop_if_cancelled(item_id)
                self.db.update_grab(item_id, progress=fraction)
        return report

    def _download_with_fallback(self, item_id, candidates, tmp_dir):
        """(candidate, DownloadedFile, "") on success, else (None, None, reason)
        where reason is the last error — shown in the queue and the ntfy ping."""
        tried_candidates = 0
        rejected = set()  # providers whose credentials failed: skip their candidates
        last_error = ""
        for c in candidates:
            provider = self._provider(c.provider)
            if not provider or c.provider in rejected:
                continue
            for _attempt in range(2):  # up to 2 attempts per candidate
                try:
                    df = provider.download(c, tmp_dir,
                                           progress_cb=self._progress(item_id))
                    return c, df, ""
                except ProviderAuthError as exc:
                    self._auth_failed(item_id, provider, exc)
                    rejected.add(c.provider)
                    last_error = str(exc)
                    break
                except Exception as exc:
                    self._stop_if_cancelled(item_id)         # a provider may wrap what the progress callback raised
                    last_error = f"{c.provider}: {exc_text(exc)}"
                    log.warning("Download failed (%s/%s): %s", c.provider, c.provider_track_id,
                                exc_text(exc))
            if c.provider in rejected:
                continue  # not a real try: fall through to the next provider's candidates
            tried_candidates += 1
            if tried_candidates >= 3:  # fall through only a few before giving up
                break
        return None, None, last_error

    @staticmethod
    def _cand_row(c) -> dict:
        import json
        return {"provider": c.provider, "provider_track_id": c.provider_track_id,
                "title": c.title, "artist": c.artist, "album": c.album,
                "duration_ms": c.duration_ms, "isrc": c.isrc, "quality": c.quality,
                "score": c.score, "score_breakdown": json.dumps(c.score_breakdown),
                "url": c.url, "cover_url": c.cover_url, "rank": c.rank}

    def process_item(self, item: dict) -> str:
        """Run one queue item through the pipeline. Returns the terminal status."""
        self.busy.add(item["id"])
        try:
            return self._process(item)
        except GrabCancelled:
            log.info("Grab item %s was cancelled", item["id"])
            return "skipped"
        finally:
            self.busy.discard(item["id"])

    def _step(self, item_id: int, status: str, detail: str = "") -> None:
        """Move on to the next stage, unless the item was cancelled meanwhile: then stop."""
        if not self.db.transition(item_id, status, detail, unless="skipped"):
            raise GrabCancelled

    def _stop_if_cancelled(self, item_id: int) -> None:
        if (self.db.get_grab_item(item_id) or {"status": "skipped"})["status"] == "skipped":
            raise GrabCancelled

    def _process(self, item: dict) -> str:
        item_id, tmp_dir = item["id"], ""
        try:
            self._backfill_isrc(item)
            self._fill_metadata(item)
            meta = _meta_from_item(item)
            meta["norm_title"] = normalize_title(meta.get("title"))
            meta["norm_artist"] = normalize_artist(meta.get("artist"))
            score_meta = TrackMeta.from_row(item)
            # A folder of its own per run: an item that was cancelled and queued again may still have a worker on it,
            # whose clean-up must not take this run's files.
            os.makedirs(self.grab_tmp, exist_ok=True)
            tmp_dir = tempfile.mkdtemp(prefix=f"{item_id}-", dir=self.grab_tmp)
            # Inbox choice: skip search, download the user-picked candidate.
            chosen_id = item.get("chosen_candidate_id")
            if chosen_id:
                row = self.db.get_grab_candidate(chosen_id)
                if not row:
                    self._step(item_id, "failed", "chosen candidate no longer available")
                    return "failed"
                self._step(item_id, "downloading", "user choice")
                return self._download_and_finish(item, meta, [self._candidate_from_row(row)], tmp_dir)

            # 1 — search (honoring a user search override) + score against the real track
            self._step(item_id, "searching")
            override = (item.get("search_override") or "").strip()
            search_meta = TrackMeta(title=override, artist="") if override else score_meta
            asked: set = set()
            candidates = self._search_and_score(search_meta, score_meta, item_id, asked)
            self.db.add_grab_candidates(item_id, [self._cand_row(c) for c in candidates])
            if not candidates:
                self._step(item_id, "awaiting_user", "no candidates found")
                self._notify_ambiguous(item, None)
                return "awaiting_user"

            best = candidates[0]
            if self.dry_run:
                self._step(item_id, "awaiting_user",
                                   f"dry run — best {best.score:.2f} ({best.provider})")
                return "awaiting_user"
            if best.score < self.auto_accept:
                self._step(item_id, "awaiting_user",
                                   f"best {best.score:.2f} below auto-accept")
                self._notify_ambiguous(item, best)
                return "awaiting_user"

            def more() -> list:
                """The next provider's candidates, once nothing found so far could be downloaded."""
                new = self._search_and_score(search_meta, score_meta, item_id, asked)
                if new:
                    candidates.extend(new)
                    self.db.add_grab_candidates(item_id, [self._cand_row(c) for c in self._rank(candidates)])
                return new

            self._step(item_id, "downloading")
            return self._download_and_finish(item, meta, candidates, tmp_dir, more)
        except GrabCancelled:
            raise
        except Exception as exc:
            log.exception("Grab item %s failed: %s", item_id, exc)
            self.db.update_grab(item_id, error=str(exc)[:500],
                                attempts=(item.get("attempts") or 0) + 1)
            self._step(item_id, "failed", str(exc)[:200])
            return "failed"
        finally:
            if tmp_dir:
                shutil.rmtree(tmp_dir, ignore_errors=True)

    def _download_sure_ones(self, item_id: int, candidates: list, tmp_dir: str, more):
        """``_download_with_fallback`` for candidates nobody looked at: only those that score high enough to take
        without asking, then the same from each provider not searched yet."""
        reason, new = "", candidates
        while new:
            sure = [c for c in new if c.score >= self.auto_accept]
            chosen, downloaded, why = self._download_with_fallback(item_id, sure, tmp_dir)
            if downloaded:
                return chosen, downloaded, ""
            reason, new = why or reason, more()
        return None, None, reason

    def _download_and_finish(self, item: dict, meta: dict, candidates: list, tmp_dir: str, more=None) -> str:
        """Download the best available candidate then transcode → tag → move →
        BPM → done. Shared by the auto-accept path (which passes ``more``) and inbox 'choose'."""
        item_id = item["id"]
        chosen, downloaded, reason = (self._download_sure_ones(item_id, candidates, tmp_dir, more) if more
                                      else self._download_with_fallback(item_id, candidates, tmp_dir))
        if not downloaded and more:
            left = [c for c in candidates if c.score < self.auto_accept and self._provider(c.provider)]
            if left:                               # not sure enough to take one of these without asking
                self.db.update_grab(item_id, error=f"the best match could not be downloaded: {reason}"[:500],
                                    attempts=(item.get("attempts") or 0) + 1)
                self._step(item_id, "awaiting_user", f"the best match could not be downloaded; {len(left)} other(s) to choose from")
                self._notify_ambiguous(item, left[0])
                return "awaiting_user"
        if not downloaded:
            error = f"all downloads failed — {reason}" if reason else "all downloads failed"
            self.db.update_grab(item_id, error=error[:500],
                                attempts=(item.get("attempts") or 0) + 1)
            self._step(item_id, "failed", error[:200])
            self._notify_failure(item, reason)
            return "failed"
        # Queued with an id alone and no catalogue knew it: what was found is better than "Unknown Artist".
        blank = {k: getattr(chosen, k) for k in ("title", "artist", "album") if not meta.get(k) and getattr(chosen, k)}
        meta.update(blank)
        item.update(blank)
        self.db.update_grab(item_id, provider=chosen.provider, **blank)

        # 3 — transcode to the single output format
        self._step(item_id, "transcoding")
        out_path, warn = transcode(downloaded.path, tmp_dir, self.output_format, f"grab_{item_id}")
        if warn:
            self._step(item_id, "transcoding", warn)

        # 4 — descriptive tags + cover. Tag/cover writes are non-fatal (the audio
        #     is fine), but record any failure as a warning event so it's visible
        #     instead of buried in the logs.
        self._step(item_id, "tagging")
        tag_warn = write_track_tags(out_path, meta,
                                    spotify_id_tag=bool(self.config.get("write_spotify_id_tag", True)))
        if tag_warn:
            self.db.add_grab_event(item_id, "warning", tag_warn)
        cover = fetch_cover(meta.get("cover_url"))
        if cover:
            cover_warn = embed_cover(out_path, cover)
            if cover_warn:
                self.db.add_grab_event(item_id, "warning", cover_warn)
        # Lyrics (opt-in via lyrics_enabled): fetched from LRCLIB and embedded
        # while the file is still staged. Grabbed files always embed — a sidecar
        # would need its own move into the filing root. Non-fatal like tags/cover.
        lyrics_text = ""
        if self.config.get("lyrics_enabled"):
            try:
                lyr = fetch_lyrics(meta.get("artist") or "", meta.get("title") or "",
                                   meta.get("album") or "", meta.get("duration_ms"))
                lyrics_text = (lyr or {}).get("synced") or (lyr or {}).get("plain") or ""
                if lyrics_text and not write_lyrics(out_path, lyrics_text):
                    lyrics_text = ""
            except Exception as exc:
                self.db.add_grab_event(item_id, "warning", f"lyrics fetch failed: {exc}")
                lyrics_text = ""

        # 5 — place. Atomic: copy to a non-audio temp name next to the target (so a
        #     watcher never schedules it), then os.replace. /data and the music dir may
        #     be different filesystems, hence copy rather than rename. copy2 keeps the
        #     mtime of the staged file; nothing rewrites the file after this point.
        if item.get("final_path"):
            self.db.update_grab(item_id, final_path=None)    # another version was chosen: recovery must not take the old file for it
        self._step(item_id, "placing")
        ext = profile_ext(self.output_format)
        rel = render(self.path_template, meta, ext)
        with _PLACE_LOCK:
            final = unique_path(self.dest_root, rel)
            os.makedirs(os.path.dirname(final), exist_ok=True)
            self.db.update_grab(item_id, final_path=final)  # lets startup recovery finish a crash
            part = os.path.join(os.path.dirname(final), f".mg_part_{item_id}.part")
            shutil.copy2(out_path, part)
            os.replace(part, final)
        self._record_placed(item_id, final, meta, chosen.provider)

        # 6 — done + notify + post-import hooks
        self.db.update_grab(item_id, progress=1.0, final_path=final)
        self.db.transition(item_id, "done", os.path.basename(final))   # filed: too late to cancel
        self.db.bump_grabbed_total()   # all-time tally (survives queue cleanup)
        self._notify_done(item)
        self._after_placed(item_id, final, meta)
        return "done"

    def _rel_to_root(self, path: str) -> str:
        return PurePosixPath(*os.path.relpath(path, self.dest_root).split(os.sep)).as_posix()

    def _ledger_rel(self, path: str) -> str:
        """POSIX path relative to the library root; the absolute path if it is outside it."""
        rel = os.path.relpath(path, self.library_root)
        if rel.startswith(".."):
            return path
        return PurePosixPath(*rel.split(os.sep)).as_posix()

    def _record_placed(self, item_id: int, final: str, meta: dict, provider: str) -> None:
        """Ledger row for the placed file (the replacement for ``tracks.managed`` +
        the Spotify-id stamp). Written before analysis/hooks run."""
        self.db.record_grabbed_file(
            spotify_track_id=meta.get("spotify_track_id") or "", isrc=meta.get("isrc") or "",
            rel_path=self._ledger_rel(final), abs_path=final, queue_item_id=item_id,
            provider=provider or "", output_format=self.output_format,
            placed_hash=file_token(final))

    def _after_placed(self, item_id: int, final: str, meta: dict) -> None:
        placed = PlacedFile(path=final, rel_path=self._rel_to_root(final), meta=meta,
                            queue_item_id=item_id)
        try:
            res = self.analysis.after_place(placed)
            if res and res.detail:
                self.db.add_grab_event(item_id, "analysis", res.detail)
        except Exception as exc:  # implementations shouldn't raise; belt and braces
            log.warning("Post-download analysis failed for item %s: %s", item_id, exc_text(exc))
        for hook in self.on_placed:
            try:
                hook(placed)
            except Exception as exc:
                log.warning("Post-import hook failed for item %s: %s", item_id, exc_text(exc))

    def recover_placed(self, item: dict) -> bool:
        """Startup recovery for an item left in 'placing' by a crash: if its final file
        is already there (os.replace is atomic, so it is complete) finish the item instead
        of re-downloading it. Returns True when the item was completed."""
        final = item.get("final_path") or ""
        if not final or not os.path.isfile(final):
            return False
        meta = _meta_from_item(item)
        try:
            self._record_placed(item["id"], final, meta, item.get("provider") or "")
        except Exception as exc:
            log.warning("Recovery could not record %s: %s", final, exc_text(exc))
            return False
        self.db.update_grab(item["id"], progress=1.0)
        self.db.transition(item["id"], "done", f"recovered: {os.path.basename(final)}")
        self.db.bump_grabbed_total()
        self._after_placed(item["id"], final, meta)
        return True

    # ── notifications (ntfy never fails the pipeline) ──────────────────────────
    def _click_url(self, path):
        base = (self.config.get("ui_public_url") or "").rstrip("/")
        return f"{base}{path}" if base else ""

    def _notify_ambiguous(self, item, best):
        if not self.notifier:
            return
        hint = f"Resolve: python -m music_grabber inbox show {item['id']}"
        body = (f"Best match {best.score:.2f} via {best.provider}. {hint}"
                if best else f"No confident match found. {hint}")
        url = self._click_url(f"/inbox/{item['id']}")
        try:
            self.notifier.send_grabber(
                f"Needs review: {item.get('artist')} – {item.get('title')}",
                body, click_url=url, priority="default", tags="mag",
                actions=f"view, Open inbox, {url}" if url else "")
        except Exception:
            pass

    def _notify_failure(self, item, reason=""):
        if not self.notifier:
            return
        body = "No provider could download this track."
        if reason:
            body += f"\nLast error: {reason}"
        try:
            self.notifier.send_grabber(
                f"Grab failed: {item.get('artist')} – {item.get('title')}",
                body, priority="high", tags="x")
        except Exception:
            pass

    def _auth_failed(self, item_id, provider, exc):
        """A provider rejected its credentials: note it on the item, log it, and
        ping ntfy (throttled — every queued item would hit the same wall)."""
        msg = str(exc)
        log.warning("%s: %s", provider.name, msg)
        if item_id is not None:
            try:
                self.db.add_grab_event(item_id, "warning", msg)
            except Exception:
                pass
        now = time.monotonic()
        with self._auth_lock:
            last = getattr(provider, "_auth_alerted_at", None)
            if last is not None and now - last < self.AUTH_ALERT_INTERVAL:
                return
            provider._auth_alerted_at = now
        if not self.notifier:
            return
        others = [p.name for p in self.providers if p is not provider]
        tail = (f" Downloads fall back to {', '.join(others)} until then." if others
                else " Nothing can be downloaded until then.")
        url = self._click_url("/settings")
        try:
            self.notifier.send_grabber(
                f"{provider.name.capitalize()} login failed", msg + "." + tail,
                click_url=url, priority="high", tags="key",
                actions=f"view, Open settings, {url}" if url else "")
        except Exception:
            pass

    def _notify_done(self, item):
        if not self.notifier or not self.config.get("ntfy_notify_done", True):
            return
        try:
            self.notifier.send_grabber(
                f"↓ {item.get('artist')} – {item.get('title')}", "Downloaded and tagged.",
                priority="low", tags="arrow_down")
        except Exception:
            pass


class GrabPool:
    """N worker threads claiming pending items. Own stop event (separate from the
    scanner's). Started from main()."""

    def __init__(self, config, db, notifier=None, analysis=None, on_placed=None):
        self.config = config
        self.db = db
        self.pipeline = GrabPipeline(config, db, notifier=notifier, analysis=analysis,
                                     on_placed=on_placed)
        self.n = max(1, min(3, int(config.get("grab_workers", 1))))
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    def start(self):
        # Startup recovery: finish items that crashed after placing their file, return
        # the other in-flight rows to pending, wipe the temp area.
        for item in self.db.get_queue("placing"):
            if self.pipeline.recover_placed(item):
                log.info("Grab recovery: completed item %s from its placed file", item["id"])
        reset = self.db.reset_inflight_grabs()
        if reset:
            log.info("Grab recovery: reset %d in-flight item(s) to pending", reset)
        # One-time cleanup of any unbounded event history from before the per-item cap.
        try:
            pruned = self.db.prune_grab_events()
            if pruned:
                log.info("Grab recovery: pruned %d stale audit event(s)", pruned)
        except Exception as exc:  # pragma: no cover - best effort
            log.warning("Grab event prune failed (continuing): %s", exc)
        shutil.rmtree(self.pipeline.grab_tmp, ignore_errors=True)
        os.makedirs(self.pipeline.grab_tmp, exist_ok=True)
        for i in range(self.n):
            t = threading.Thread(target=self._loop, name=f"GrabWorker-{i}", daemon=True)
            t.start()
            self._threads.append(t)
        log.info("GrabPool started with %d worker(s)", self.n)

    def _loop(self):
        while not self._stop.is_set():
            try:
                item = self.db.claim_next_grab()
            except Exception as exc:          # a full disk, a locked database: this worker must outlive it
                log.error("GrabWorker could not read the queue (%s); trying again", exc)
                self._stop.wait(5)
                continue
            if not item:
                self._stop.wait(2)
                continue
            try:
                self.pipeline.process_item(item)
            except Exception as exc:  # belt and suspenders
                log.exception("GrabWorker crashed on item %s: %s", item.get("id"), exc)
            time.sleep(0)  # yield

    def stop(self):
        self._stop.set()

    def join(self, timeout: float = 5.0):
        """Wait up to `timeout` seconds total for workers to finish, after stop()."""
        end = time.monotonic() + timeout
        for t in self._threads:
            remaining = end - time.monotonic()
            if remaining <= 0:
                break
            t.join(remaining)
