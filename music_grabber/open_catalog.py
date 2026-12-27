"""The catalogue without Deezer: MusicBrainz, ListenBrainz and iTunes, in the shapes deezer_catalog.py returns.

Deezer ends unauthenticated access to its public API in January 2027. catalog.py decides which of the two answers;
this one covers the same pages:

    songs and albums by text     iTunes (covers, previews), else MusicBrainz
    artists, discographies       MusicBrainz (official releases only: no bootlegs)
    top songs, similar artists   ListenBrainz
    30-second previews           iTunes, found by artist and title
    a song by ISRC               MusicBrainz

Ids say where they come from: a MusicBrainz id is a UUID (artist, release group or recording), an iTunes id is ``it``
and a number, and a Deezer id is a bare number. They travel in the fields still called ``dz_id``.

MusicBrainz allows one call a second and is often busy, iTunes about 20 a minute, so answers are kept for a while.
Every failure is a ``CatalogError``, like Deezer's.
"""

import logging
import re
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Optional

from .deezer_catalog import CatalogError, _year
from .itunes import Itunes, ItunesError
from .listenbrainz import ListenBrainz, ListenBrainzError, caa_url
from .matching import confident_match
from .musicbrainz import MusicBrainz, MusicBrainzError
from .text import normalize_artist, title_key

log = logging.getLogger(__name__)

UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
ITUNES_ID = re.compile(r"it\d{1,15}")
_SINGLE_EP = re.compile(r"\s+-\s+(Single|EP)$")
# MusicBrainz's secondary types: kept under our own kind, or not music an artist page should list.
SECONDARY = (("Compilation", "compile"), ("Live", "live"), ("DJ-mix", "remix"), ("Remix", "remix"), ("Demo", "demo"),
             ("Mixtape/Street", "remix"))
NOT_LISTED = {"Interview", "Audiobook", "Audio drama", "Spokenword"}
RELEASE_PAGES = 3            # pages of 100 release groups read per artist
SIMILAR = 12
VARIOUS = "89ad4ac3-39f7-470e-963a-56509c546377"

_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="catalog")


def is_mbid(ref) -> bool:
    return bool(UUID.fullmatch(str(ref or "")))


def is_itunes(ref) -> bool:
    return bool(ITUNES_ID.fullmatch(str(ref or "")))


def _quote(text: str) -> str:
    """A phrase for MusicBrainz's search (Lucene): only quotes and backslashes matter inside quotes."""
    return '"' + str(text or "").replace("\\", " ").replace('"', " ").strip() + '"'


def _credit(x: dict) -> tuple[str, str]:
    """(name as printed, first artist's MBID) of an artist credit."""
    credit = [c for c in x.get("artist-credit") or [] if isinstance(c, dict)]
    name = "".join((c.get("name") or "") + (c.get("joinphrase") or "") for c in credit)
    return name, str(((credit[0].get("artist") or {}).get("id") if credit else "") or "")


def _group_cover(group_id: str, size: int = 250) -> str:
    return f"https://coverartarchive.org/release-group/{group_id}/front-{size}" if group_id else ""


def _art(row: dict, px: int = 300) -> str:
    return str(row.get("artworkUrl100") or "").replace("100x100bb", f"{px}x{px}bb")


def _kind(group: dict) -> str:
    second = group.get("secondary-types") or []
    for name, kind in SECONDARY:
        if name in second:
            return kind
    return (group.get("primary-type") or "other").lower()


# ── our shapes ────────────────────────────────────────────────────────────────
def itunes_track(r: dict) -> dict:
    return {"dz_id": f"it{r['trackId']}", "title": r.get("trackName") or "", "artist": r.get("artistName") or "",
            "artist_id": f"it{r['artistId']}" if r.get("artistId") else "",
            "album": _SINGLE_EP.sub("", r.get("collectionName") or ""),
            "album_id": f"it{r['collectionId']}" if r.get("collectionId") else "",
            "duration_ms": r.get("trackTimeMillis") or None, "preview_url": r.get("previewUrl") or "",
            "cover_url": _art(r), "explicit": r.get("trackExplicitness") == "explicit", "track_no": r.get("trackNumber"),
            "disc_no": r.get("discNumber"), "year": _year(r.get("releaseDate") or "")}


def itunes_album(r: dict) -> dict:
    title = r.get("collectionName") or ""
    suffix = _SINGLE_EP.search(title)
    return {"dz_id": f"it{r['collectionId']}", "title": _SINGLE_EP.sub("", title), "artist": r.get("artistName") or "",
            "artist_id": f"it{r['artistId']}" if r.get("artistId") else "", "cover_url": _art(r),
            "year": _year(r.get("releaseDate") or ""), "release_date": (r.get("releaseDate") or "")[:10],
            "track_count": r.get("trackCount"), "kind": suffix.group(1).lower() if suffix else "album",
            "explicit": r.get("collectionExplicitness") == "explicit"}


def itunes_artist(r: dict) -> dict:
    return {"dz_id": f"it{r['artistId']}", "name": r.get("artistName") or "", "image_url": "", "fans": None, "album_count": None}


def mb_artist(a: dict) -> dict:
    return {"dz_id": a["id"], "name": a.get("name") or "", "image_url": "", "fans": None, "album_count": None,
            "note": a.get("disambiguation") or ""}


def mb_group(g: dict, artist: Optional[dict] = None) -> dict:
    name, aid = _credit(g)
    date = g.get("first-release-date") or ""
    return {"dz_id": g["id"], "title": g.get("title") or "", "artist": name or (artist or {}).get("name") or "",
            "artist_id": aid or (artist or {}).get("dz_id") or "", "cover_url": _group_cover(g["id"]), "year": _year(date),
            "release_date": date, "track_count": None, "kind": _kind(g), "explicit": False}


def _best_release(releases: list) -> dict:
    """Of the releases a recording is on, the one it belongs to: official, a studio album, the earliest."""
    def rank(r):
        g = r.get("release-group") or {}
        return (r.get("status") != "Official", bool(g.get("secondary-types")), g.get("primary-type") != "Album",
                r.get("date") or "9999")
    return min(releases, key=rank) if releases else {}


def mb_track(r: dict) -> dict:
    """A recording from a MusicBrainz search. Its preview is looked up when it is played (``preview_later``)."""
    name, aid = _credit(r)
    rel = _best_release(r.get("releases") or [])
    group = rel.get("release-group") or {}
    return {"dz_id": r["id"], "title": r.get("title") or "", "artist": name, "artist_id": aid,
            "album": group.get("title") or rel.get("title") or "", "album_id": group.get("id") or "",
            "duration_ms": r.get("length") or None, "preview_url": "", "preview_later": True,
            "cover_url": _group_cover(group.get("id") or ""), "explicit": False, "track_no": None, "disc_no": None,
            "year": _year(rel.get("date") or r.get("first-release-date") or ""),
            "isrc": (r.get("isrcs") or [""])[0]}


def lb_track(r: dict) -> dict:
    """One of ListenBrainz's popular recordings."""
    return {"dz_id": r["recording_mbid"], "title": r.get("recording_name") or "", "artist": r.get("artist_name") or "",
            "artist_id": (r.get("artist_mbids") or [""])[0], "album": r.get("release_name") or "", "album_id": "",
            "duration_ms": r.get("length") or None, "preview_url": "", "preview_later": True,
            "cover_url": caa_url(r.get("caa_release_mbid"), r.get("caa_id")), "explicit": False, "track_no": None,
            "disc_no": None, "year": None}


class _Kept:
    """The last answers, each for ``ttl`` seconds."""

    def __init__(self, ttl: float, most: int = 400, clock: Callable = time.monotonic):
        self.ttl, self.most, self._clock = ttl, most, clock
        self._rows: OrderedDict = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key, make: Callable):
        with self._lock:
            hit = self._rows.get(key)
        if hit and self._clock() - hit[0] < self.ttl:
            return hit[1]
        value = make()                               # raising keeps nothing: a failure is asked again
        with self._lock:
            self._rows[key] = (self._clock(), value)
            while len(self._rows) > self.most:
                self._rows.popitem(last=False)
        return value


class OpenCatalog:
    def __init__(self, mb: Optional[MusicBrainz] = None, lb: Optional[ListenBrainz] = None,
                 itunes: Optional[Itunes] = None, ttl: float = 3600):
        self.mb, self.lb, self.itunes = mb or MusicBrainz(), lb or ListenBrainz(), itunes or Itunes()
        self._kept = _Kept(ttl)

    # ── the three services, their failures as CatalogError ────────────────────
    def _mb(self, path: str, params: Optional[dict] = None) -> Optional[dict]:
        try:
            return self._kept.get((path, tuple(sorted((params or {}).items()))),
                                  lambda: self.mb.get(path, params, tries=2, timeout=10))
        except MusicBrainzError as exc:
            raise CatalogError(str(exc)) from None

    def _lb(self, fn: Callable, *a):
        try:
            return self._kept.get((fn.__name__, *map(str, a)), lambda: fn(*a))
        except ListenBrainzError as exc:
            raise CatalogError(str(exc)) from None

    def _it_search(self, entity: str, term: str, limit: int, patient: bool = False) -> list[dict]:
        return self._kept.get(("it", entity, term.casefold(), limit),
                              lambda: self.itunes.search(entity, term, limit, patient))

    def _it_lookup(self, ref: str, entity: str = "") -> list[dict]:
        try:
            return self._kept.get(("itl", ref, entity), lambda: self.itunes.lookup(ref.removeprefix("it"), entity))
        except ItunesError as exc:
            raise CatalogError(str(exc)) from None

    # ── search ────────────────────────────────────────────────────────────────
    def search(self, kind: str, query: str, limit: int = 25) -> list:
        """kind: track | artist | album. Deezer's ``artist:"x" track:"y"`` form is read as plain words."""
        if kind not in ("track", "artist", "album"):
            raise CatalogError(f"cannot search for '{kind}'")
        query = re.sub(r'\b(?:artist|track|album):"([^"]*)"', r"\1", query).strip()
        if kind == "artist":
            return self._artists(query, limit)
        try:
            if kind == "track":
                return [itunes_track(r) for r in self._it_search("song", query, limit) if r.get("trackId")]
            return [itunes_album(r) for r in self._it_search("album", query, limit) if r.get("collectionId")]
        except ItunesError:
            pass
        words = re.findall(r"\w+", query)[:12]
        if not words:
            return []
        # Every word somewhere in the title or the artist: a plain search ranks tributes named "Artist - Title" first.
        field = "recording" if kind == "track" else "releasegroup"
        lucene = " AND ".join(f'({field}:"{w}" OR artist:"{w}")' for w in words)
        if kind == "track":
            return [mb_track(r) for r in (self._mb("recording", {"query": lucene, "limit": limit}) or {}).get("recordings") or []]
        rows = (self._mb("release-group", {"query": lucene, "limit": limit}) or {}).get("release-groups") or []
        return [mb_group(g) for g in rows]

    def _artists(self, query: str, limit: int) -> list:
        try:
            rows = (self._mb("artist", {"query": query.replace(":", " "), "dismax": "true", "limit": limit}) or {}).get("artists") or []
            return [mb_artist(a) for a in rows if a.get("id") != VARIOUS]
        except CatalogError:
            try:
                return [itunes_artist(r) for r in self._it_search("musicArtist", query, limit) if r.get("artistId")]
            except ItunesError as exc:
                raise CatalogError(str(exc)) from None

    def find_song(self, artist: str, title: str) -> Optional[dict]:
        """The recording with exactly this artist and title (normalised), or None: never a guess."""
        rows = (self._mb("recording", {"query": f"recording:{_quote(title)} AND artist:{_quote(artist)}", "limit": 10})
                or {}).get("recordings") or []
        want = (normalize_artist(artist), title_key(title))
        hits = [r for r in rows if (normalize_artist(_credit(r)[0]), title_key(r.get("title"))) == want]
        # Of several recordings the one that is on a proper album, not a live or karaoke take of the same name.
        hits.sort(key=lambda r: bool((_best_release(r.get("releases") or []).get("release-group") or {"secondary-types": 1})
                                     .get("secondary-types")))
        return mb_track(hits[0]) if hits else None

    # ── artists ───────────────────────────────────────────────────────────────
    def artist_of_deezer(self, dz_id: str) -> Optional[tuple[str, str]]:
        """(MBID, name) of the artist MusicBrainz links to this Deezer page, or None. Asks MusicBrainz only."""
        d = self._mb("url", {"resource": f"https://www.deezer.com/artist/{dz_id}", "inc": "artist-rels"})
        found = [r["artist"] for r in (d or {}).get("relations") or [] if (r.get("artist") or {}).get("id")]
        return (found[0]["id"], found[0].get("name") or "") if len({a["id"] for a in found}) == 1 else None

    def match_artist(self, name: str, isrcs=(), dz_id: str = "") -> tuple[Optional[str], float, str]:
        """(MBID | None, confidence, how) for one of your artists: MusicBrainz's own link to the Deezer page, then the
        credit of a song you have by ISRC, then a name that only one artist has. Namesakes are left unmatched."""
        norm = normalize_artist(name)
        if dz_id:
            linked = self.artist_of_deezer(dz_id)
            if linked:
                return linked[0], 1.0, "link"
        for isrc in isrcs:
            for r in self._by_isrc(isrc):
                for c in r.get("artist-credit") or []:
                    if normalize_artist(c.get("name")) == norm and (c.get("artist") or {}).get("id"):
                        return c["artist"]["id"], 1.0, "isrc"
        rows = (self._mb("artist", {"query": f"artist:{_quote(name)}", "limit": 10}) or {}).get("artists") or []
        same = [a for a in rows if normalize_artist(a.get("name")) == norm]
        if len(same) == 1:
            return same[0]["id"], 0.8, "name"
        return None, 0.0, "none"

    def artist_info(self, ref: str) -> dict:
        if is_itunes(ref):
            row = next((r for r in self._it_lookup(ref) if r.get("artistId")), None)
            if not row:
                raise CatalogError("no such artist")
            return itunes_artist(row)
        a = self._mb(f"artist/{ref}")
        if not a or not a.get("id"):
            raise CatalogError("no such artist")
        return mb_artist(a)

    def artist_albums(self, ref: str, limit: int = 100) -> list:
        """An artist's official albums, EPs and singles with the date each first came out."""
        if is_itunes(ref):
            return [itunes_album(r) for r in self._it_lookup(ref, "album") if r.get("wrapperType") == "collection"]
        out = []
        for page in range(RELEASE_PAGES):
            d = self._mb("release-group", {"artist": ref, "limit": 100, "offset": page * 100,
                                           "release-group-status": "website-default"}) or {}
            rows = d.get("release-groups") or []
            out += [mb_group(g, {"dz_id": ref}) for g in rows
                    if not NOT_LISTED & set(g.get("secondary-types") or []) and g.get("primary-type") != "Broadcast"]
            if not rows or (page + 1) * 100 >= (d.get("release-group-count") or 0):
                break
        return sorted(out, key=lambda a: a["release_date"], reverse=True)

    def artist_top(self, ref: str, limit: int = 10) -> list:
        return [lb_track(r) for r in self._lb(self.lb.top_recordings, ref)[:limit] if r.get("recording_mbid")]

    def artist_related(self, ref: str, limit: int = SIMILAR) -> list:
        """ListenBrainz's similar artists. An artist known only from iTunes has none."""
        if not is_mbid(ref):
            return []
        out = []
        for mbid, songs in self._lb(self.lb.artist_radio, ref).items():
            if mbid != ref and songs:
                out.append({"dz_id": mbid, "name": songs[0].get("similar_artist_name") or "", "image_url": "",
                            "fans": None, "album_count": None})
        return [a for a in out if a["name"]][:limit]

    def artist_radio(self, ref: str) -> list:
        """Songs around an artist: a few from each similar one."""
        if not is_mbid(ref):
            return []
        # The list mixes hits with takes nobody plays: each artist's most listened ones.
        songs = {k: sorted(v, key=lambda s: -(s.get("total_listen_count") or 0))
                 for k, v in self._lb(self.lb.artist_radio, ref).items()}
        turns = [s["recording_mbid"] for i in range(3) for rows in songs.values()
                 for s in rows[i:i + 1] if s.get("recording_mbid")]
        meta = self._lb(self.lb.recording_metadata, turns) if turns else {}
        out = []
        for i in turns:
            m = meta.get(i) or {}
            artist, rec, rel = m.get("artist") or {}, m.get("recording") or {}, m.get("release") or {}
            first = (artist.get("artists") or [{}])[0]
            if rec.get("name") and artist.get("name"):
                out.append({"dz_id": i, "title": rec["name"], "artist": artist["name"], "artist_id": first.get("artist_mbid") or "",
                            "album": rel.get("name") or "", "album_id": rel.get("release_group_mbid") or "",
                            "duration_ms": rec.get("length") or None, "preview_url": "", "preview_later": True,
                            "cover_url": caa_url(rel.get("caa_release_mbid"), rel.get("caa_id")), "explicit": False,
                            "track_no": None, "disc_no": None, "year": rel.get("year")})
        return out

    def artist_page(self, ref: str) -> dict:
        """Everything an artist page shows. The artist must be found; what else could not be read is empty and named in
        ``missing``: MusicBrainz is often too busy to answer, and an artist without albums would look like a fact."""
        ahead = _pool.submit(self._quiet, self.artist_albums, ref) if is_mbid(ref) else None      # kept for below
        info = self.artist_info(ref)
        if is_itunes(ref):                       # an iTunes search result: MusicBrainz's page when the name is certain
            try:
                mbid, _, _ = self.match_artist(info["name"])
            except CatalogError:
                mbid = None
            if mbid:
                ref, info = mbid, {**info, "dz_id": mbid}

        songs = self.artist_top if is_mbid(ref) else (
            lambda r: [itunes_track(x) for x in self._it_lookup(r, "song") if x.get("trackId")][:10])
        jobs = {"top": _pool.submit(self._quiet, songs, ref), "related": _pool.submit(self._quiet, self.artist_related, ref),
                "albums": ahead or _pool.submit(self._quiet, self.artist_albums, ref)}
        got = {k: j.result() for k, j in jobs.items()}
        return {"artist": info, **{k: v or [] for k, v in got.items()}, "missing": sorted(k for k, v in got.items() if v is None)}

    @staticmethod
    def _quiet(fn: Callable, ref: str) -> Optional[list]:
        try:
            return fn(ref)
        except CatalogError as exc:
            log.info("Not read for the artist page: %s", exc)
            return None

    # ── albums ────────────────────────────────────────────────────────────────
    def album_page(self, ref: str) -> dict:
        if is_itunes(ref):
            rows = self._it_lookup(ref, "song")
            head = next((r for r in rows if r.get("wrapperType") == "collection"), None)
            if not head:
                raise CatalogError("no such album")
            tracks = [{**itunes_track(r), "album_artist": head.get("artistName") or ""} for r in rows
                      if r.get("trackId") and r.get("kind") == "song"]
            return {"album": itunes_album(head), "tracks": tracks}
        d = self._mb("release", {"release-group": ref, "inc": "recordings+artist-credits+isrcs+release-groups",
                                 "status": "official", "limit": 25}) or {}
        releases = [r for r in d.get("releases") or [] if any(m.get("tracks") for m in r.get("media") or [])]
        if not releases:
            raise CatalogError("MusicBrainz has no track list for this release")
        # Editions differ in length: the commonest one, and of those the first that came out.
        sizes = [sum(m.get("track-count") or 0 for m in r["media"]) for r in releases]
        usual = max(sizes, key=lambda n: (sizes.count(n), -n))
        rel = min((r for r, n in zip(releases, sizes) if n == usual), key=lambda r: r.get("date") or "9999")
        name, aid = _credit(rel)
        group = {"id": ref, "title": rel.get("title"), **(rel.get("release-group") or {})}
        album = {**mb_group(group), "artist": name, "artist_id": aid, "track_count": usual}
        tracks = []
        for medium in rel["media"]:
            for t in medium.get("tracks") or []:
                rec = t.get("recording") or {}
                who, who_id = _credit(t) if t.get("artist-credit") else (name, aid)
                tracks.append({"dz_id": rec.get("id") or t.get("id"), "title": t.get("title") or rec.get("title") or "",
                               "artist": who, "album_artist": name, "artist_id": who_id, "album": album["title"], "album_id": ref,
                               "duration_ms": t.get("length") or rec.get("length") or None, "preview_url": "",
                               "preview_later": True, "cover_url": album["cover_url"], "explicit": False,
                               "track_no": t.get("position"), "disc_no": medium.get("position"), "year": album["year"],
                               "isrc": (rec.get("isrcs") or [""])[0]})
        return {"album": album, "tracks": tracks}

    def find_album(self, artist: str, title: str) -> Optional[dict]:
        """The album with exactly this artist and title (normalised), or None."""
        rows = (self._mb("release-group", {"query": f"releasegroup:{_quote(title)} AND artist:{_quote(artist)}", "limit": 10})
                or {}).get("release-groups") or []
        want = (normalize_artist(artist), title_key(title))
        return next((v for v in map(mb_group, rows)
                     if (normalize_artist(v["artist"]), title_key(v["title"])) == want), None)

    # ── one song ──────────────────────────────────────────────────────────────
    def _by_isrc(self, isrc: str) -> list[dict]:
        isrc = re.sub(r"[^A-Z0-9]", "", str(isrc or "").upper())
        return (self._mb("recording", {"query": f"isrc:{isrc}", "limit": 5}) or {}).get("recordings") or [] if isrc else []

    def track_page(self, ref: str) -> dict:
        """One song by its id or ``isrc:<ISRC>``, in our shape with its ISRC. ``{}`` when nobody knows it."""
        if ref.startswith("isrc:"):
            rows = self._by_isrc(ref[5:])
            return {**mb_track(rows[0]), "isrc": ref[5:].upper()} if rows else {}
        if is_itunes(ref):
            row = next((r for r in self._it_lookup(ref) if r.get("trackId")), None)
            return {**itunes_track(row), "isrc": ""} if row else {}
        r = self._mb(f"recording/{ref}", {"inc": "artist-credits+isrcs+releases+release-groups"})
        return mb_track(r) if r and r.get("id") else {}

    def itunes_match(self, artist: str, title: str, duration_ms=None, album: str = "", patient: bool = False) -> Optional[dict]:
        """The raw iTunes song that surely is this one, or None. Raises ItunesError."""
        want = {"title": title, "artist": artist, "duration_ms": duration_ms, "album": album}
        hits = [r for r in self._it_search("song", f"{artist} {title}", 10, patient) if r.get("trackId")]
        same = [r for r in hits if confident_match(want, {
            "title": r.get("trackName") or "", "artist": r.get("artistName") or "", "duration_ms": r.get("trackTimeMillis"),
            "album": _SINGLE_EP.sub("", r.get("collectionName") or "")})]
        return same[0] if same else None

    def preview(self, artist: str, title: str, duration_ms=None) -> str:
        """A 30-second preview for a song known by name, "" when iTunes has none or cannot be asked."""
        if not (artist and title):
            return ""
        try:
            # The length only has to be close: without it a match on names alone is asked for, as for a typed request.
            row = self.itunes_match(artist, title, duration_ms) or (self.itunes_match(artist, title) if duration_ms else None)
        except ItunesError:
            return ""
        return (row or {}).get("previewUrl") or ""

    def track_preview_url(self, ref: str) -> str:
        try:
            t = self.track_page(ref)
        except CatalogError:
            return ""
        return t.get("preview_url") or self.preview(t.get("artist", ""), t.get("title", ""), t.get("duration_ms"))
