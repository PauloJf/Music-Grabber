"""Connection, schema creation and pre-migration backup."""

import logging
import os
import sqlite3
import threading
from contextlib import closing, contextmanager

from ..config import __version__
from ..text import title_key

log = logging.getLogger(__name__)


class _DBBase:
    def __init__(self, db_path: str):
        self.db_path = db_path
        self._idle: list[sqlite3.Connection] = []        # open connections nobody is using, reused by _connect
        self._idle_lock = threading.Lock()
        self._view = None                                # (library revision, library_browse.View), see db/library.py
        self._view_lock = threading.Lock()
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        self._backup_once()
        self._init_db()
        self._restrict_permissions()

    def _restrict_permissions(self) -> None:
        """The database holds the Spotify refresh token: owner read/write only (best effort)."""
        for suffix in ("", "-wal", "-shm"):
            try:
                if os.path.exists(self.db_path + suffix):
                    os.chmod(self.db_path + suffix, 0o600)
            except OSError:  # pragma: no cover - read-only mounts, foreign owners
                pass

    def _backup_once(self) -> None:
        """Copy the DB file to ``<db>.bak-<version>`` before migrating, once per
        version. No-op on a fresh/empty DB. Never fatal."""
        try:
            if not os.path.isfile(self.db_path) or os.path.getsize(self.db_path) == 0:
                return
            bak = f"{self.db_path}.bak-{__version__}"
            if os.path.exists(bak):
                return
            part = bak + ".part"
            if os.path.exists(part): os.remove(part)
            # SQLite's own backup, not a file copy: writes still in the -wal file (an unclean stop) are included.
            with closing(self._open()) as src, closing(sqlite3.connect(part)) as dst:
                src.backup(dst)
            os.chmod(part, 0o600)                        # it holds the Spotify refresh token too
            os.replace(part, bak)
            log.info("DB backup written before migration: %s", os.path.basename(bak))
        except Exception as exc:  # pragma: no cover - best effort
            log.warning("DB pre-migration backup failed (continuing): %s", exc)

    MAX_IDLE = 8

    def _open(self) -> sqlite3.Connection:
        """A connection of the caller's own, to be closed by the caller."""
        conn = sqlite3.connect(self.db_path, timeout=30, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        # Foreign keys are off by default in SQLite and scoped per connection.
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    @contextmanager
    def _connect(self):
        """``with self._connect() as conn``: commits on success, rolls back on an error. Connections are reused: opening
        one parses the whole schema, which costs more than most queries here. Each block has its connection to itself
        (nested blocks get two), and one that saw an error is closed rather than reused."""
        with self._idle_lock:
            conn = self._idle.pop() if self._idle else None
        conn = conn or self._open()
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            conn.close()
            raise
        with self._idle_lock:
            if len(self._idle) < self.MAX_IDLE:
                self._idle.append(conn)
                return
        conn.close()

    def close(self) -> None:
        """Close the idle connections (the last one out folds the write-ahead log into the database file)."""
        with self._idle_lock:
            idle, self._idle = self._idle, []
        for conn in idle:
            conn.close()

    def _init_db(self):
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            self._create_tables(conn)
            # Start the lifetime "tracks grabbed" tally at the ledger size when the
            # counter row is missing (a fresh or imported database).
            # (A scalar subquery, not `SELECT COUNT(*) ... WHERE`: an aggregate returns one
            # row even when the WHERE excludes everything, which broke every reopen.)
            conn.execute(
                "INSERT INTO app_counters (key, value) "
                "SELECT 'grabbed_total', (SELECT COUNT(*) FROM grabbed_files) "
                "WHERE NOT EXISTS (SELECT 1 FROM app_counters WHERE key='grabbed_total')")
            conn.commit()

    def _create_tables(self, conn):
        """All CREATE ... IF NOT EXISTS, safe to re-run. Later versions add columns
        with additive ALTER TABLE ADD COLUMN checks below the CREATEs."""
        # Spotify playlists only (BPM Tagger's table also held navidrome/local rows).
        conn.execute("""
            CREATE TABLE IF NOT EXISTS playlists (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                spotify_id     TEXT UNIQUE NOT NULL,
                name           TEXT,
                snapshot_id    TEXT,
                enabled        INTEGER DEFAULT 1,
                image_url      TEXT,
                track_count    INTEGER DEFAULT 0,
                last_synced_at TEXT,
                created_at     TEXT
            )
        """)
        # Membership state (is_new / removed_at) is independent of local availability
        # (match_status). No UNIQUE(playlist_id, position): positions are rewritten on
        # every sync, the diff keys on source_track_id in Python instead. Columns match
        # BPM Tagger's playlist_tracks so the import tool is a straight copy.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS playlist_tracks (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                playlist_id       INTEGER NOT NULL,
                source_track_id   TEXT,                     -- spotify track id (diff key)
                spotify_track_id  TEXT,
                position          INTEGER,
                title             TEXT,
                artist            TEXT,
                album             TEXT,
                album_artist      TEXT,
                duration_ms       INTEGER,
                isrc              TEXT,
                track_no          INTEGER,
                disc_no           INTEGER,
                year              INTEGER,
                cover_url         TEXT,
                added_at          TEXT,
                norm_title        TEXT,
                norm_artist       TEXT,
                match_status      TEXT DEFAULT 'unknown',   -- have | missing | unknown
                matched_file_path TEXT,
                first_seen_at     TEXT,
                is_new            INTEGER DEFAULT 0,
                removed_at        TEXT,                     -- tombstone (NULL = present)
                FOREIGN KEY (playlist_id) REFERENCES playlists(id) ON DELETE CASCADE
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_pt_playlist ON playlist_tracks(playlist_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_pt_sid ON playlist_tracks(spotify_track_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_pt_src ON playlist_tracks(playlist_id, source_track_id)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS grab_queue (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                playlist_track_id   INTEGER,
                spotify_track_id    TEXT,
                title               TEXT,
                artist              TEXT,
                album               TEXT,
                album_artist        TEXT,
                duration_ms         INTEGER,
                isrc                TEXT,
                track_no            INTEGER,
                disc_no             INTEGER,
                year                INTEGER,
                cover_url           TEXT,
                status              TEXT DEFAULT 'pending',
                provider            TEXT,
                chosen_candidate_id INTEGER,
                search_override     TEXT,
                error               TEXT,
                attempts            INTEGER DEFAULT 0,
                progress            REAL DEFAULT 0,
                tmp_path            TEXT,
                final_path          TEXT,
                priority            INTEGER DEFAULT 0,
                created_at          TEXT,
                updated_at          TEXT,
                note                TEXT
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_gq_status ON grab_queue(status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_gq_sid ON grab_queue(spotify_track_id)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS grab_candidates (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                queue_item_id     INTEGER NOT NULL,
                provider          TEXT,
                provider_track_id TEXT,
                title             TEXT,
                artist            TEXT,
                album             TEXT,
                duration_ms       INTEGER,
                isrc              TEXT,
                quality           TEXT,
                score             REAL,
                score_breakdown   TEXT,
                url               TEXT,
                cover_url         TEXT,
                rank              INTEGER,
                FOREIGN KEY (queue_item_id) REFERENCES grab_queue(id) ON DELETE CASCADE
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_gc_item ON grab_candidates(queue_item_id)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS grab_events (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                queue_item_id INTEGER NOT NULL,
                event         TEXT,
                detail        TEXT,
                created_at    TEXT,
                FOREIGN KEY (queue_item_id) REFERENCES grab_queue(id) ON DELETE CASCADE
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ge_item ON grab_events(queue_item_id)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS oauth_tokens (
                service       TEXT UNIQUE NOT NULL,
                access_token  TEXT,
                refresh_token TEXT,
                expires_at    TEXT,
                scope         TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role          TEXT NOT NULL DEFAULT 'user',
                prefs         TEXT NOT NULL DEFAULT '{}',
                created_at    TEXT,
                last_login    TEXT
            )
        """)
        conn.execute("CREATE TABLE IF NOT EXISTS user_avatars (user_id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        # Two-step sign-in: `confirmed` 0 while it is being set up; `last_step` so a code works once; `recovery` hashes.
        conn.execute("CREATE TABLE IF NOT EXISTS user_totp (user_id INTEGER PRIMARY KEY, secret TEXT NOT NULL, confirmed INTEGER NOT NULL "
                     "DEFAULT 0, last_step INTEGER NOT NULL DEFAULT -1, recovery TEXT NOT NULL DEFAULT '[]')")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id    INTEGER NOT NULL,
                created_at TEXT,
                expires_at TEXT NOT NULL,
                last_seen  TEXT,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS app_counters (
                key   TEXT PRIMARY KEY,
                value INTEGER NOT NULL DEFAULT 0
            )
        """)
        # What Music Grabber itself filed. "Managed" == "has a row here"; also the
        # Spotify-id fast path of library matching (docs/plans/extraction.md §3).
        # `rel_path` is relative to the library root so a changed mount point doesn't
        # strand the ledger; `placed_hash` is size:mtime of the file as placed.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS grabbed_files (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                spotify_track_id TEXT,
                isrc             TEXT,
                rel_path         TEXT NOT NULL UNIQUE,
                abs_path         TEXT NOT NULL,
                queue_item_id    INTEGER,
                provider         TEXT,
                output_format    TEXT,
                placed_hash      TEXT,
                placed_at        TEXT
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_gf_sid ON grabbed_files(spotify_track_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_gf_isrc ON grabbed_files(isrc)")
        # The library index cache (docs/plans/extraction.md §2.1). Every LibrarySource
        # loads into this table; matching queries it locally.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS library_tracks (
                path         TEXT PRIMARY KEY,           -- POSIX, relative to the library root
                change_token TEXT,
                source       TEXT,
                title        TEXT,
                artist       TEXT,
                album        TEXT,
                album_artist TEXT,
                duration_ms  INTEGER,
                isrc         TEXT,
                track_no     INTEGER,
                disc_no      INTEGER,
                year         INTEGER,
                norm_title   TEXT,
                norm_artist  TEXT,
                spotify_track_id TEXT                     -- our own file tag (Q3), filesystem source only
            )
        """)
        if "spotify_track_id" not in {r[1] for r in conn.execute("PRAGMA table_info(library_tracks)")}:
            conn.execute("ALTER TABLE library_tracks ADD COLUMN spotify_track_id TEXT")   # pre-Q3 database
        conn.execute("CREATE INDEX IF NOT EXISTS idx_lt_spotify_id ON library_tracks(spotify_track_id)")
        # Navidrome playlist mirror (Q5): a per-playlist switch and what we last wrote.
        if "mirror" not in {r[1] for r in conn.execute("PRAGMA table_info(playlists)")}:
            conn.execute("ALTER TABLE playlists ADD COLUMN mirror INTEGER DEFAULT 1")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS playlist_mirrors (
                playlist_id  INTEGER PRIMARY KEY REFERENCES playlists(id) ON DELETE CASCADE,
                remote_id    TEXT,
                remote_name  TEXT,
                paths_hash   TEXT,
                content_hash TEXT,
                matched      INTEGER DEFAULT 0,
                unresolved   INTEGER DEFAULT 0,
                state        TEXT,
                note         TEXT,
                last_error   TEXT,
                synced_at    TEXT
            )
        """)
        # Looked up ignoring case, which an index with the default collation cannot serve (it was a full scan per track).
        conn.execute("DROP INDEX IF EXISTS idx_lt_isrc")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_lt_isrc_nc ON library_tracks(isrc COLLATE NOCASE)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_lt_norm_artist ON library_tracks(norm_artist)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_lt_norm_title ON library_tracks(norm_title)")
        # Integration API (docs/plans/integration-and-suggestions.md, part 1): scoped keys for
        # other apps (stored hashed), and where a queue item came from.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS api_keys (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                name         TEXT NOT NULL UNIQUE COLLATE NOCASE,
                key_hash     TEXT NOT NULL UNIQUE,
                scopes       TEXT NOT NULL,
                created_by   TEXT,
                created_at   TEXT,
                last_used_at TEXT,
                revoked_at   TEXT
            )
        """)
        queue_cols = {r[1] for r in conn.execute("PRAGMA table_info(grab_queue)")}
        for col in ("requested_by", "source_ref", "requested_for", "dz_track_id", "genre"):
            if col not in queue_cols:
                conn.execute(f"ALTER TABLE grab_queue ADD COLUMN {col} TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_gq_source ON grab_queue(requested_by, source_ref)")
        # New releases (docs/plans/integration-and-suggestions.md, part 2). artist_map answers
        # "which Deezer artist is this library artist?" (a row with no dz_artist_id caches "no
        # confident match"); artist_checks and release_cache hold what Deezer last said; the prefs
        # and dismissals are per user (user 0 is the API token).
        conn.execute("""
            CREATE TABLE IF NOT EXISTS artist_map (
                norm_name    TEXT PRIMARY KEY,
                name         TEXT,
                dz_artist_id TEXT,
                confidence   REAL,
                source       TEXT,
                active       INTEGER DEFAULT 0,
                mapped_at    TEXT
            )
        """)
        if "image_url" not in {r[1] for r in conn.execute("PRAGMA table_info(artist_map)")}:
            conn.execute("ALTER TABLE artist_map ADD COLUMN image_url TEXT")        # the artist's photo, for the library browser
        conn.execute("""
            CREATE TABLE IF NOT EXISTS artist_checks (
                dz_artist_id TEXT PRIMARY KEY,
                name         TEXT,
                checked_at   TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS release_cache (
                dz_artist_id  TEXT NOT NULL,
                dz_album_id   TEXT NOT NULL,
                title         TEXT,
                kind          TEXT,
                release_date  TEXT,
                cover_url     TEXT,
                artist_name   TEXT,
                first_seen_at TEXT,
                PRIMARY KEY (dz_artist_id, dz_album_id)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_rc_date ON release_cache(release_date)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS artist_prefs (
                user_id          INTEGER NOT NULL,
                dz_artist_id     TEXT NOT NULL,
                name             TEXT,
                follow           INTEGER DEFAULT 0,
                hide_releases    INTEGER DEFAULT 0,
                hide_suggestions INTEGER DEFAULT 0,
                PRIMARY KEY (user_id, dz_artist_id)
            )
        """)
        # What a Deezer id (artist or track) is called elsewhere, saved while Deezer answers (id_bridge.py): the MusicBrainz
        # id of an artist ('' when nobody could say), the ISRC of a track. The dz_* columns above and below hold whichever
        # catalogue's id is in use: a bare number is Deezer's, a UUID MusicBrainz's, "it..." iTunes's.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS catalog_ids (
                kind       TEXT NOT NULL,
                dz_id      TEXT NOT NULL,
                mbid       TEXT NOT NULL DEFAULT '',
                isrc       TEXT NOT NULL DEFAULT '',
                name       TEXT NOT NULL DEFAULT '',
                artist     TEXT NOT NULL DEFAULT '',
                checked_at TEXT,
                PRIMARY KEY (kind, dz_id)
            )
        """)
        # Suggestions: every album of a mapped artist (gaps), related artists (artists you may like),
        # and the stars read from the library server (taste).
        conn.execute("""
            CREATE TABLE IF NOT EXISTS album_cache (
                dz_artist_id TEXT NOT NULL,
                dz_album_id  TEXT NOT NULL,
                title        TEXT,
                norm_title   TEXT,
                kind         TEXT,
                release_date TEXT,
                cover_url    TEXT,
                track_count  INTEGER,
                artist_name  TEXT,
                PRIMARY KEY (dz_artist_id, dz_album_id)
            )
        """)
        for r in conn.execute("SELECT rowid, title FROM album_cache WHERE norm_title='' AND title<>''").fetchall():
            conn.execute("UPDATE album_cache SET norm_title=? WHERE rowid=?", (title_key(r[1]), r[0]))   # before title_key
        conn.execute("""
            CREATE TABLE IF NOT EXISTS related_cache (
                dz_artist_id TEXT NOT NULL,
                rel_id       TEXT NOT NULL,
                rel_name     TEXT,
                image_url    TEXT,
                fans         INTEGER,
                rank         INTEGER,
                PRIMARY KEY (dz_artist_id, rel_id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS related_checks (
                dz_artist_id TEXT PRIMARY KEY,
                checked_at   TEXT
            )
        """)
        # Stars per account (user_id 0: the installation's library login). The pre-1.9 table had no user_id;
        # it is only a cache of the server's stars, so it is dropped and read again.
        if (conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='artist_taste'").fetchone()
                and "user_id" not in {r[1] for r in conn.execute("PRAGMA table_info(artist_taste)")}):
            conn.execute("DROP TABLE artist_taste")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS artist_taste (
                user_id   INTEGER NOT NULL DEFAULT 0,
                norm_name TEXT NOT NULL,
                starred   INTEGER NOT NULL,
                PRIMARY KEY (user_id, norm_name)
            )
        """)
        # What each account played lately per artist (see taste.py), and the songs suggested to it. Both are caches.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS artist_plays (
                user_id   INTEGER NOT NULL,
                norm_name TEXT NOT NULL,
                name      TEXT NOT NULL,
                plays     INTEGER NOT NULL,
                score     REAL NOT NULL,
                source    TEXT NOT NULL,
                PRIMARY KEY (user_id, norm_name)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS song_suggestions (
                user_id INTEGER NOT NULL,
                dz_id   TEXT NOT NULL,
                rank    INTEGER NOT NULL,
                source  TEXT NOT NULL,
                because TEXT NOT NULL DEFAULT '',
                track   TEXT NOT NULL,
                PRIMARY KEY (user_id, dz_id)
            )
        """)
        # An account's own Navidrome (Subsonic) login: the player streams and scrobbles as them, and their
        # stars weigh their suggestions. The password is kept as typed (Subsonic's token auth needs it) and
        # never leaves the server.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_subsonic (
                user_id    INTEGER PRIMARY KEY,
                url        TEXT NOT NULL DEFAULT '',
                username   TEXT NOT NULL,
                password   TEXT NOT NULL,
                updated_at TEXT
            )
        """)
        # Which new releases the ntfy ping has already mentioned (so each is announced once).
        conn.execute("""
            CREATE TABLE IF NOT EXISTS release_notified (
                dz_album_id TEXT PRIMARY KEY,
                notified_at TEXT
            )
        """)
        # Wrapped: a user's ListenBrainz listens, cached (see db/wrapped.py).
        conn.execute("""
            CREATE TABLE IF NOT EXISTS lb_listens (
                lb_user        TEXT NOT NULL COLLATE NOCASE,
                listened_at    INTEGER NOT NULL,
                msid           TEXT NOT NULL DEFAULT '',
                artist         TEXT,
                title          TEXT,
                release        TEXT,
                credits        TEXT,
                duration_ms    INTEGER,
                isrc           TEXT,
                recording_mbid TEXT,
                cover_url      TEXT,
                PRIMARY KEY (lb_user, listened_at, msid)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS lb_years (
                lb_user   TEXT NOT NULL COLLATE NOCASE,
                year      INTEGER NOT NULL,
                complete  INTEGER NOT NULL DEFAULT 0,
                final     INTEGER NOT NULL DEFAULT 0,
                full_at   TEXT,
                synced_at TEXT,
                PRIMARY KEY (lb_user, year)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS lb_extras (
                lb_user    TEXT NOT NULL COLLATE NOCASE,
                year       INTEGER NOT NULL,
                data       TEXT,
                fetched_at TEXT,
                PRIMARY KEY (lb_user, year)
            )
        """)
        # Wrapped's "more" cards: recording metadata from ListenBrainz and release languages from MusicBrainz, shared by
        # every user and year (a recording's genres and year do not depend on who played it).
        conn.execute("""
            CREATE TABLE IF NOT EXISTS lb_recordings (
                mbid       TEXT PRIMARY KEY,
                data       TEXT,
                fetched_at TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS mb_releases (
                mbid       TEXT PRIMARY KEY,
                language   TEXT NOT NULL DEFAULT '',
                fetched_at TEXT
            )
        """)
        if "artist_mbids" not in {r[1] for r in conn.execute("PRAGMA table_info(lb_listens)")}:
            conn.execute("ALTER TABLE lb_listens ADD COLUMN artist_mbids TEXT")
        if "version" not in {r[1] for r in conn.execute("PRAGMA table_info(lb_years)")}:
            conn.execute("ALTER TABLE lb_years ADD COLUMN version INTEGER NOT NULL DEFAULT 0")
        # Songs to add to an account's BPM Tagger library once BPM Tagger holds them
        # (tagger_link.py). One row per (owner, song); retried until found or too old.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS tagger_claims (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                owner      TEXT NOT NULL,
                song_key   TEXT NOT NULL,
                title      TEXT,
                artist     TEXT,
                isrc       TEXT,
                state      TEXT NOT NULL DEFAULT 'pending',
                result     TEXT,
                attempts   INTEGER NOT NULL DEFAULT 0,
                next_at    TEXT,
                created_at TEXT,
                updated_at TEXT,
                UNIQUE (owner, song_key)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tc_due ON tagger_claims(state, next_at)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS item_dismissals (
                user_id INTEGER NOT NULL,
                kind    TEXT NOT NULL,
                ref     TEXT NOT NULL,
                PRIMARY KEY (user_id, kind, ref)
            )
        """)
