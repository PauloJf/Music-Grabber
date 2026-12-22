"""Browsing your own library by artist, album and track (the Artists / Albums views).

Pure functions over the cached library rows: no network, no files. The index has no ids, so artists and albums are
addressed by name and matched on a normalised form (case, accents, "feat." and edition words such as "(Deluxe)" do
not split an album in two).

* An album belongs to its **album artist**, else the track artist. "Various Artists" compilations are their own
  bucket.
* An artist also *appears on* albums where they are credited on a track ("A, B" credits count for each name).
"""

import string
import unicodedata
from collections import Counter, defaultdict
from functools import cached_property, lru_cache
from typing import Optional, Union

from .text import extract_feat, normalize_artist_name, normalize_title, split_artist_credits

VARIOUS = {"various artists", "various", "va", "v a", "varios artistas", "vários artistas", "varios", "diversos"}
NO_ALBUM = "(no album)"


@lru_cache(maxsize=16384)
def akey(name: Optional[str]) -> str:
    return normalize_artist_name(name)


@lru_cache(maxsize=16384)
def albkey(title: Optional[str]) -> str:
    return normalize_title(title)


def fold(text: str) -> str:
    """Lower-case and strip accents, for substring matching ("Não" -> "nao")."""
    if text.isascii():
        return text.lower()
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))


_ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)


def _listed(row: dict) -> tuple:
    """Artist, album, disc, track, title, path; ignoring ASCII case only, as SQLite's NOCASE does."""
    def nc(v): return (v or "").translate(_ASCII_LOWER)
    who = row["album_artist"] if row["album_artist"] is not None else row["artist"]
    return nc(who), nc(row["album"]), row["disc_no"] or 0, row["track_no"] or 0, nc(row["title"]), row["path"]


def names_in(artist: Optional[str]) -> list[str]:
    """The individual names in a credit string: "A feat. B", "A, B" and "A / B" are two artists each."""
    base, feats = extract_feat(artist)
    # extract_feat leaves the dot of "feat." on the next name (text.py is pinned to BPM Tagger's copy), so trim it here
    return split_artist_credits(base) + [f.lstrip(" .,;:-") for f in feats if f.lstrip(" .,;:-")]


def owner_of(row: dict) -> str:
    """The artist an album is filed under."""
    name = (row.get("album_artist") or "").strip()
    if name:
        return name
    credits = names_in(row.get("artist"))
    return credits[0] if credits else (row.get("artist") or "").strip() or "Unknown artist"


def credited(row: dict) -> list[str]:
    """Every artist name a track is credited to (the album artist included)."""
    names = [owner_of(row)] + names_in(row.get("artist"))
    seen, out = set(), []
    for n in names:
        k = akey(n)
        if k and k not in seen:
            seen.add(k)
            out.append(n)
    return out


def disc_order(row: dict) -> tuple:
    return row.get("disc_no") or 1, row.get("track_no") or 10_000


def _common(values) -> str:
    c = Counter(v for v in values if v)
    return c.most_common(1)[0][0] if c else ""


def _album_summary(key: tuple, rows: list[dict]) -> dict:
    years = [r["year"] for r in rows if r.get("year")]
    first = sorted(rows, key=disc_order)[:3]
    return {"artist_key": key[0], "album_key": key[1], "artist": _common(owner_of(r) for r in rows),
            "title": _common((r.get("album") or "").strip() for r in rows) or NO_ALBUM, "year": max(years) if years else None,
            "tracks": len(rows), "cover_paths": [r["path"] for r in first if r.get("path")]}


class View:
    """The library rows with the groupings every page needs, worked out once (``Database.library_view`` keeps one until
    the library changes). Read-only and shared between requests: the functions below hand out copies."""

    def __init__(self, rows: list[dict]):
        self.rows = rows
        self.by_artist: dict[str, list[dict]] = defaultdict(list)      # artist key -> rows crediting them
        self.groups: dict[tuple, list[dict]] = defaultdict(list)       # (owner key, album key) -> rows
        self._names: dict[str, Counter] = defaultdict(Counter)
        albums: dict[str, set] = defaultdict(set)
        for r in rows:
            group = (akey(owner_of(r)), albkey(r.get("album")))
            self.groups[group].append(r)
            for n in credited(r):
                k = akey(n)
                self.by_artist[k].append(r)
                self._names[k][n] += 1
                albums[k].add(group)
        self._album_count = {k: len(v - {(k, "")}) for k, v in albums.items()}
        # Plain dicts from here on: looking up what is not there must not add it.
        self.by_artist, self.groups, self._names = dict(self.by_artist), dict(self.groups), dict(self._names)

    def name_of(self, key: str) -> str:
        """The spelling most tracks use for an artist, "" when unknown."""
        names = self._names.get(key)
        return names.most_common(1)[0][0] if names else ""

    @cached_property
    def by_path(self) -> dict[str, dict]:
        return {r["path"]: r for r in self.rows}

    @cached_property
    def listing(self) -> list[tuple[str, dict]]:
        """(folded text to search in, row) for every track, in the Tracks page's order."""
        cols = ("title", "artist", "album", "album_artist", "path")
        return [(fold(" ".join(r[c] or "" for c in cols)), r) for r in sorted(self.rows, key=_listed)]

    @cached_property
    def artists(self) -> list[dict]:
        out = [{"key": k, "name": self.name_of(k), "tracks": len(rs), "albums": self._album_count[k]}
               for k, rs in self.by_artist.items()]
        return sorted(out, key=lambda a: (a["key"] in VARIOUS, akey(a["name"])))

    @cached_property
    def albums(self) -> list[dict]:
        out = [_album_summary(k, g) for k, g in self.groups.items() if k[1]]
        return sorted(out, key=lambda a: (akey(a["title"]), akey(a["artist"])))


Rows = Union[View, list]


def _view(rows: Rows) -> View:
    return rows if isinstance(rows, View) else View(rows)


def artists(rows: Rows, query: str = "") -> list[dict]:
    q = akey(query)
    return [dict(a) for a in _view(rows).artists if not q or q in akey(a["name"])]


def artist_page(rows: Rows, name: str) -> Optional[dict]:
    v, key = _view(rows), akey(name)
    mine = v.by_artist.get(key)
    if not key or not mine:
        return None
    own: dict = defaultdict(list)
    appears: dict = defaultdict(list)
    for r in mine:
        group = (akey(owner_of(r)), albkey(r.get("album")))
        (own if group[0] == key else appears)[group].append(r)

    def summarise(groups):
        return sorted((_album_summary(k, g) for k, g in groups.items()),
                      key=lambda a: (a["title"] == NO_ALBUM, -(a["year"] or 0), akey(a["title"])))
    return {"key": key, "name": v.name_of(key) or name, "tracks": len(mine), "albums": summarise(own),
            "appears_on": summarise(appears)}


def owned_index(rows: Rows, artist: str) -> tuple[Counter, set]:
    """What you own by one artist (credited on the track, so collaborations count): tracks per normalised album title,
    and the normalised titles of all their tracks."""
    mine = _view(rows).by_artist.get(akey(artist), [])
    return Counter(albkey(r.get("album")) for r in mine), {normalize_title(r.get("title")) for r in mine}


# How the Albums page can be ordered; within equal values, by title.
ALBUM_SORTS = {"title": None, "artist": lambda a: (a["artist_key"] in VARIOUS, akey(a["artist"])),
               "newest": lambda a: -(a["year"] or 0), "oldest": lambda a: a["year"] or 9999}


def albums(rows: Rows, query: str = "", sort: str = "title") -> list[dict]:
    q = akey(query)
    out = [dict(a) for a in _view(rows).albums if not q or q in akey(a["title"]) or q in akey(a["artist"])]
    return sorted(out, key=ALBUM_SORTS[sort]) if ALBUM_SORTS.get(sort) else out


def album_page(rows: Rows, artist: str, album: str) -> Optional[dict]:
    key = (akey(artist), "" if album == NO_ALBUM else albkey(album))
    group = _view(rows).groups.get(key)
    if not group:
        return None
    tracks = sorted(group, key=lambda r: (*disc_order(r), akey(r.get("title"))))
    return {**_album_summary(key, group), "discs": len({r.get("disc_no") or 1 for r in group}),
            "tracks_list": [{"path": r["path"], "title": r.get("title") or r["path"].rsplit("/", 1)[-1],
                             "artist": r.get("artist") or "", "track_no": r.get("track_no"), "disc_no": r.get("disc_no"),
                             "duration_ms": r.get("duration_ms")} for r in tracks]}
