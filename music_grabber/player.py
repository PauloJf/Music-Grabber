"""Play your library in the browser through your Subsonic server (Navidrome).

The web UI's player plays tracks from the library index. This module finds each file's song id on the server,
opens the server's ``stream`` for it (the API relays it, Range requests included, so seeking works) and scrobbles
plays so they count in Navidrome. The browser never sees the Subsonic credentials.

Finding a song id: first a ``search3`` for the track's title (fast, one request), then, if that names nothing
exactly, a walk of the whole library, kept for a while. Both use the playlist mirror's ``SongIndex`` rules
(same path, path suffix, ISRC, artist + title near the duration), so an ambiguous file is never played as the
wrong song.
"""

import logging
import threading
import time
from typing import Callable, Optional

import requests

from .library_opensubsonic import OpenSubsonicSource
from .mirror import SongIndex
from .subsonic import SubsonicError, auth_params, call
from .subsonic import get as subsonic_get
from .text import normalize_artist, title_key

log = logging.getLogger(__name__)

INDEX_MIN_GAP = 60             # the full song index is rebuilt on a miss, but not more often than this
EXTENSIONS_TTL = 3600          # what the server says it supports is asked again after this long (5 min after a failure)
BITRATES = (0, 96, 128, 192, 256, 320)   # the stream's maxBitRate choices (0: the file as it is)
SEARCH_SONGS = 50
STREAM_HEADERS = ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges", "Last-Modified", "ETag")
COVER_HEADERS = ("Content-Type", "Last-Modified", "ETag")
# What is relayed comes from a server an account chose, and is served from our own address: pictures only as raster
# images (an SVG can hold script), and never more than this much of one.
COVER_TYPES = ("image/jpeg", "image/jpg", "image/png", "image/webp", "image/gif", "image/avif", "image/bmp")
MAX_COVER_BYTES = 10 * 1024 * 1024
MAX_COVER_SECONDS = 30


def media_type(content_type: str) -> str:
    """A relayed audio file's Content-Type, or a neutral one when it claims to be something else (a page, an SVG)."""
    kind = (content_type or "").split(";")[0].strip().lower()
    return content_type if kind.startswith(("audio/", "video/")) or kind == "application/ogg" else "application/octet-stream"

# getAlbumList2's list types: the shelves the Library's Listening page shows, and the rest a client may ask for.
ALBUM_LISTS = ("newest", "recent", "frequent", "highest", "random", "starred", "alphabeticalByName",
               "alphabeticalByArtist", "byYear", "byGenre")


class SubsonicPlayer:
    def __init__(self, url: str, *, user: str = "", password: str = "", api_key: str = "", label: str = "navidrome",
                 session=None, timeout: float = 20, clock: Callable[[], float] = time.monotonic):
        self.url, self.label = url.rstrip("/"), label
        self._auth = {"user": user, "password": password, "api_key": api_key}
        self._session, self._timeout, self._clock = session, timeout, clock
        self._ids: dict[str, str] = {}                  # library path -> song id, once found
        self._index: Optional[SongIndex] = None
        self._built = 0.0
        self._lock = threading.Lock()
        self.can_share = True                           # until it says it has no such thing
        self._ext: Optional[tuple[float, dict]] = None    # (asked at, {extension name: [versions]})

    def _api(self, endpoint: str, **params) -> dict:
        return call(self.url, endpoint, params, timeout=self._timeout, session=self._session, **self._auth)

    # ── song ids ──────────────────────────────────────────────────────────────
    def song_id(self, path: str, tags: Optional[dict] = None, title: str = "") -> Optional[str]:
        """The server's song id for a library file, or None when it cannot be named exactly.
        Raises SubsonicError when the server cannot be reached."""
        if path in self._ids:
            return self._ids[path]
        sid = None
        if title:
            found = (self._api("search3", query=title, artistCount=0, albumCount=0, songCount=SEARCH_SONGS)
                     .get("searchResult3") or {}).get("song") or []
            sid = SongIndex(found).find(path, tags)
        if not sid:
            sid = self._full_index().find(path, tags)
        if sid:
            self._ids[path] = sid
        return sid

    def forget(self, path: str) -> bool:
        """Drop what is known of a file's song id: the server has no such song (a rescan can give a file another id).
        True when there was something to drop, so looking it up again may help."""
        return self._ids.pop(path, None) is not None

    def _full_index(self) -> SongIndex:
        """Every song on the server. Asked for only after a miss, so it is rebuilt then unless it is very recent
        (a file Navidrome has not scanned yet must not cause a walk per request)."""
        with self._lock:
            if self._index is None or self._clock() - self._built > INDEX_MIN_GAP:
                source = OpenSubsonicSource(self.url, api_key=self._auth["api_key"], user=self._auth["user"],
                                            password=self._auth["password"], timeout=self._timeout,
                                            session=self._session)
                self._index, self._built = SongIndex(source.songs()), self._clock()
            return self._index

    # ── playing ───────────────────────────────────────────────────────────────
    def _open(self, endpoint: str, params: dict, range_header: str = ""):
        """A binary answer from the server (``stream=True``): the caller relays it and closes it. Raises SubsonicError
        when the server fails or answers with an error (JSON, XML or a page) instead of the media."""
        http = self._session or requests
        q = {**auth_params(self._auth["user"], self._auth["password"], self._auth["api_key"]), **params}
        headers = {"Range": range_header} if range_header else {}
        try:
            resp = subsonic_get(http, f"{self.url}/rest/{endpoint}", params=q, headers=headers, timeout=self._timeout, stream=True)
        except requests.RequestException as exc:
            raise SubsonicError(f"{endpoint}: request failed ({type(exc).__name__})") from None
        kind = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        picture = endpoint == "getCoverArt"
        if (resp.status_code not in (200, 206) or kind in ("application/json", "text/xml", "application/xml", "text/html")
                or (picture and kind not in COVER_TYPES)):
            status = resp.status_code
            resp.close()
            what = "picture" if picture else "audio"
            raise SubsonicError(f"{endpoint}: the server sent no {what} (HTTP {status})", status=status)
        return resp

    def open_stream(self, song_id: str, range_header: str = "", bitrate: int = 0, offset: int = 0):
        """The server's audio for one song, unread (``stream=True``): the caller relays it and closes it. ``bitrate``
        (kbit/s) asks the server to transcode to MP3 at most that rate; ``offset`` (seconds) starts a transcode there,
        where the server supports it (OpenSubsonic ``transcodeOffset``): a transcode has no byte ranges to seek by.
        Raises SubsonicError when the server fails or answers with an error instead of audio."""
        params: dict = {"id": song_id}
        if bitrate:
            params.update(maxBitRate=int(bitrate), format="mp3", estimateContentLength="true")
            if offset:
                params["timeOffset"] = int(offset)
        return self._open("stream", params, "" if bitrate and offset else range_header)

    def open_download(self, song_id: str):
        """The song's original file, unread."""
        return self._open("download", {"id": song_id})

    def open_cover(self, cover_id: str, size: int = 0):
        """The server's picture for a cover art id (an album's, a playlist's or an artist's), unread."""
        return self._open("getCoverArt", {"id": cover_id, **({"size": int(size)} if size else {})})

    def cover(self, cover_id: str, size: int = 0) -> tuple[bytes, dict]:
        """(the picture, its headers), refusing one too large to hold in memory."""
        resp = self.open_cover(cover_id, size)
        data, end = bytearray(), time.monotonic() + MAX_COVER_SECONDS
        try:
            for chunk in resp.iter_content(64 * 1024):
                data += chunk
                if len(data) > MAX_COVER_BYTES or time.monotonic() > end:
                    raise SubsonicError("getCoverArt: the picture is too large or too slow")
        except requests.RequestException as exc:
            raise SubsonicError(f"getCoverArt: request failed ({type(exc).__name__})") from None
        finally:
            resp.close()
        return bytes(data), {k: resp.headers[k] for k in COVER_HEADERS if resp.headers.get(k)}

    def lyrics(self, song_id: str) -> Optional[dict]:
        """The song's lyrics from the server (OpenSubsonic ``getLyricsBySongId``: embedded tags and .lrc files),
        as ``{'synced': bool, 'lines': [{'t': seconds or None, 'text'}]}``, synced preferred; None when it has none
        or does not offer the call. Raises SubsonicError only when the server cannot be reached."""
        try:
            got = self._api("getLyricsBySongId", id=song_id)
        except SubsonicError as exc:
            if exc.status is None and exc.code is None:
                raise
            return None                                 # not an OpenSubsonic server, or no such song
        sets = [s for s in ((got.get("lyricsList") or {}).get("structuredLyrics") or []) if s.get("line")]
        if not sets:
            return None
        best = next((s for s in sets if s.get("synced")), sets[0])
        synced = bool(best.get("synced"))
        shift = (best.get("offset") or 0) / 1000
        lines = [{"t": round(max(0.0, (ln.get("start") or 0) / 1000 - shift), 3) if synced else None,
                  "text": str(ln.get("value") or "").strip()} for ln in best["line"]]
        if not any(ln["text"] for ln in lines):
            return None
        return {"synced": synced, "lines": lines}

    def song_state(self, song_id: str) -> dict:
        """The account's star and rating for a song, and its loudness: ``{starred, rating (0-5), replay_gain}``,
        where ``replay_gain`` is OpenSubsonic's ``{track_gain, album_gain, track_peak, album_peak}`` (whichever the
        server knows) or None. Raises SubsonicError when the server fails."""
        s = self._api("getSong", id=song_id).get("song") or {}
        rg = s.get("replayGain") or {}
        gain = {k: float(rg[src]) for k, src in (("track_gain", "trackGain"), ("album_gain", "albumGain"),
                                                ("track_peak", "trackPeak"), ("album_peak", "albumPeak"))
                if isinstance(rg.get(src), (int, float)) and not isinstance(rg.get(src), bool)}
        if not any(k.endswith("_gain") for k in gain):
            gain = {}
        try:
            rating = max(0, min(5, int(s.get("userRating") or 0)))
        except (TypeError, ValueError):
            rating = 0
        return {"starred": bool(s.get("starred")), "rating": rating, "replay_gain": gain or None}

    def star(self, song_id: str, on: bool) -> None:
        self._api("star" if on else "unstar", id=song_id)

    def rate(self, song_id: str, rating: int) -> None:
        """0 clears the rating."""
        self._api("setRating", id=song_id, rating=int(rating))

    def scrobble(self, song_id: str, submission: bool) -> None:
        """``submission=False`` marks it as playing now; True records a play."""
        self._api("scrobble", id=song_id, submission="true" if submission else "false")

    # ── browsing the server (the Library's Listening, Favourites, Genres and Navidrome playlists pages) ──────
    @property
    def user(self) -> str:
        """The login's user name (empty with an API key: the server knows whose key it is, we don't)."""
        return self._auth["user"]

    def remember(self, path: str, song_id: str) -> None:
        """A library file's song id, learnt from a server list: playing it later needs no lookup."""
        if path and song_id:
            self._ids[path] = str(song_id)

    def album_list(self, kind: str, size: int = 20, offset: int = 0, genre: str = "",
                   from_year: Optional[int] = None, to_year: Optional[int] = None) -> list[dict]:
        params: dict = {"type": kind, "size": size, "offset": offset}
        if kind == "byGenre":
            params["genre"] = genre
        if kind == "byYear":
            params.update(fromYear=from_year, toYear=to_year)
        return (self._api("getAlbumList2", **params).get("albumList2") or {}).get("album") or []

    def album(self, album_id: str) -> dict:
        return self._api("getAlbum", id=album_id).get("album") or {}

    def starred(self) -> dict:
        s = self._api("getStarred2").get("starred2") or {}
        return {k: s.get(k) or [] for k in ("song", "album", "artist")}

    def genres(self) -> list[dict]:
        return (self._api("getGenres").get("genres") or {}).get("genre") or []

    def songs_by_genre(self, genre: str, count: int = 100, offset: int = 0) -> list[dict]:
        got = self._api("getSongsByGenre", genre=genre, count=count, offset=offset)
        return (got.get("songsByGenre") or {}).get("song") or []

    def playlists(self) -> list[dict]:
        return (self._api("getPlaylists").get("playlists") or {}).get("playlist") or []

    def playlist(self, playlist_id: str) -> dict:
        return self._api("getPlaylist", id=playlist_id).get("playlist") or {}

    def playlist_create(self, name: str, song_ids: list) -> dict:
        return self._api("createPlaylist", name=name, songId=[str(i) for i in song_ids]).get("playlist") or {}

    def playlist_update(self, playlist_id: str, *, name: Optional[str] = None, add: list = (), remove: list = ()) -> None:
        """``remove`` holds positions in the playlist as the server lists it (0-based)."""
        params: dict = {"playlistId": playlist_id}
        if name is not None:
            params["name"] = name
        if add:
            params["songIdToAdd"] = [str(i) for i in add]
        if remove:
            params["songIndexToRemove"] = [int(i) for i in remove]
        self._api("updatePlaylist", **params)

    def playlist_delete(self, playlist_id: str) -> None:
        self._api("deletePlaylist", id=playlist_id)

    def star_item(self, kind: str, item_id: str, on: bool) -> None:
        """Star or unstar an album or an artist (songs go through ``star``)."""
        self._api("star" if on else "unstar", **{{"album": "albumId", "artist": "artistId"}[kind]: item_id})

    def find_album(self, artist: str, title: str) -> Optional[dict]:
        """The server's album with this title by this artist (both normalized), or None when it has none, or more
        than one."""
        want_a, want_t = normalize_artist(artist), title_key(title)
        if not want_t:
            return None
        hits = (self._api("search3", query=title, artistCount=0, songCount=0, albumCount=SEARCH_SONGS)
                .get("searchResult3") or {}).get("album") or []
        same = [a for a in hits if title_key(a.get("name")) == want_t and normalize_artist(a.get("artist")) == want_a]
        return same[0] if len(same) == 1 else None

    def find_artist(self, name: str) -> Optional[dict]:
        want = normalize_artist(name)
        if not want:
            return None
        hits = (self._api("search3", query=name, albumCount=0, songCount=0, artistCount=SEARCH_SONGS)
                .get("searchResult3") or {}).get("artist") or []
        same = [a for a in hits if normalize_artist(a.get("name")) == want]
        return same[0] if len(same) == 1 else None

    # ── what the server supports (OpenSubsonic extensions) ──────────────────────
    def extensions(self) -> dict:
        """{name: [versions]} from ``getOpenSubsonicExtensions``; empty for a plain Subsonic server, and for a while
        after the server could not be reached (callers then fall back to trying)."""
        now = self._clock()
        if self._ext and now - self._ext[0] < (EXTENSIONS_TTL if self._ext[1] is not None else 300):
            return self._ext[1] or {}
        try:
            got = self._api("getOpenSubsonicExtensions").get("openSubsonicExtensions") or []
            ext = {str(e.get("name")): list(e.get("versions") or []) for e in got if isinstance(e, dict) and e.get("name")}
        except SubsonicError as exc:
            ext = {} if (exc.code is not None or exc.status == 404) else None     # None: unreachable, ask again soon
        self._ext = (now, ext)
        return ext or {}

    def song_ids(self, wanted: dict) -> dict:
        """{path: song id} for many library files at once ({path: tags}): the ones already known, then one walk of the
        whole library for the rest (never a search per file). Files it cannot name exactly are left out."""
        out = {p: self._ids[p] for p in wanted if p in self._ids}
        rest = [p for p in wanted if p not in out]
        if rest:
            index = self._full_index()
            for p in rest:
                sid = index.find(p, wanted[p])
                if sid:
                    self._ids[p] = out[p] = sid
        return out

    # ── the play queue the server keeps for the account (savePlayQueue / getPlayQueue) ──
    def play_queue(self) -> dict:
        return self._api("getPlayQueue").get("playQueue") or {}

    def save_play_queue(self, song_ids: list, current: Optional[str], position_ms: int) -> None:
        params: dict = {"id": [str(i) for i in song_ids]}
        if current:
            params.update(current=current, position=max(0, int(position_ms)))
        self._api("savePlayQueue", **params)

    # ── more about an artist or album, and the server's own radio ───────────────
    def artist_info(self, artist_id: str, count: int = 12) -> dict:
        return self._api("getArtistInfo2", id=artist_id, count=count).get("artistInfo2") or {}

    def album_info(self, album_id: str) -> dict:
        return self._api("getAlbumInfo2", id=album_id).get("albumInfo") or {}

    def top_songs(self, artist: str, count: int = 10) -> list[dict]:
        return (self._api("getTopSongs", artist=artist, count=count).get("topSongs") or {}).get("song") or []

    def similar_songs(self, song_id: str, count: int = 50) -> list[dict]:
        return (self._api("getSimilarSongs", id=song_id, count=count).get("similarSongs") or {}).get("song") or []

    def similar_songs_by_artist(self, artist_id: str, count: int = 50) -> list[dict]:
        return (self._api("getSimilarSongs2", id=artist_id, count=count).get("similarSongs2") or {}).get("song") or []

    # ── others listening, shares, bookmarks, the scan, internet radio ───────────
    def now_playing(self) -> list[dict]:
        return (self._api("getNowPlaying").get("nowPlaying") or {}).get("entry") or []

    def shares(self) -> list[dict]:
        return (self._api("getShares").get("shares") or {}).get("share") or []

    def share_create(self, ids: list, description: str = "", expires_ms: Optional[int] = None) -> dict:
        params: dict = {"id": [str(i) for i in ids]}
        if description:
            params["description"] = description
        if expires_ms:
            params["expires"] = int(expires_ms)
        try:
            got = (self._api("createShare", **params).get("shares") or {}).get("share") or []
        except SubsonicError as exc:      # servers without shared links name the method they don't have, or answer 501
            if exc.status in (404, 405, 410, 501) or "createShare" in str(exc).partition(": ")[2]:
                self.can_share = False
            raise
        return got[0] if got else {}

    def share_delete(self, share_id: str) -> None:
        self._api("deleteShare", id=share_id)

    def bookmarks(self) -> list[dict]:
        return (self._api("getBookmarks").get("bookmarks") or {}).get("bookmark") or []

    def bookmark_set(self, song_id: str, position_ms: int) -> None:
        self._api("createBookmark", id=song_id, position=max(0, int(position_ms)))

    def bookmark_delete(self, song_id: str) -> None:
        self._api("deleteBookmark", id=song_id)

    def scan_status(self) -> dict:
        return self._api("getScanStatus").get("scanStatus") or {}

    def radio_stations(self) -> list[dict]:
        got = self._api("getInternetRadioStations").get("internetRadioStations") or {}
        return got.get("internetRadioStation") or []
