"""Fuzzy match scoring + library matching.

Used both for library matching (does this Spotify track already exist on disk?) and
for ranking download-provider candidates. ``score`` is pure (rapidfuzz, no I/O);
``library_match`` asks a ``LibraryIndex`` (see library.py).
"""

from typing import Callable, Optional

from rapidfuzz import fuzz

from .text import _base_normalize, normalize_artist, normalize_title, title_key

# Tokens that mark a different recording; penalized if present on one side only.
_VARIANT_TOKENS = ("live", "remix", "cover", "acoustic", "instrumental",
                   "karaoke", "sped up", "spedup", "slowed", "reverb", "demo")


def _variant_penalty(a_title: Optional[str], b_title: Optional[str]) -> float:
    a = (a_title or "").lower()
    b = (b_title or "").lower()
    for tok in _VARIANT_TOKENS:
        if (tok in a) != (tok in b):
            return 0.15
    return 0.0


def _duration_tier(a_ms: Optional[int], b_ms: Optional[int]) -> float:
    if not a_ms or not b_ms:
        return 0.35
    delta = abs(a_ms - b_ms) / 1000.0
    if delta <= 2:
        return 1.0
    if delta <= 5:
        return 0.6
    if delta <= 10:
        return 0.2
    return 0.0


def _album_bonus(a_album: Optional[str], b_album: Optional[str]) -> float:
    na, nb = _base_normalize(a_album), _base_normalize(b_album)
    if na and nb and (na == nb or fuzz.token_sort_ratio(na, nb) >= 90):
        return 1.0
    return 0.0


def score(a: dict, b: dict) -> tuple[float, dict]:
    """Score how likely two tracks are the same recording (0..1).

    ISRC exact match short-circuits to 1.0. A duration gap over 10s hard-blocks
    the auto-accept band (result capped below AUTO_ACCEPT) unless ISRC matched.
    Both dicts use keys: title, artist, album, duration_ms, isrc.
    """
    ai, bi = (a.get("isrc") or "").strip(), (b.get("isrc") or "").strip()
    if ai and bi and ai.upper() == bi.upper():
        return 1.0, {"isrc": True, "total": 1.0}

    title = fuzz.token_sort_ratio(title_key(a.get("title")), title_key(b.get("title"))) / 100.0
    artist = fuzz.token_set_ratio(normalize_artist(a.get("artist")), normalize_artist(b.get("artist"))) / 100.0
    dur = _duration_tier(a.get("duration_ms"), b.get("duration_ms"))
    album = _album_bonus(a.get("album"), b.get("album"))
    penalty = _variant_penalty(a.get("title"), b.get("title"))

    total = 0.40 * title + 0.30 * artist + 0.20 * dur + 0.10 * album - penalty
    total = max(0.0, min(1.0, total))

    # Duration hard-block: >10s apart can't auto-accept (unless ISRC, handled above).
    dur_delta = (abs(a.get("duration_ms", 0) - b.get("duration_ms", 0)) / 1000.0
                 if a.get("duration_ms") and b.get("duration_ms") else None)
    if dur_delta is not None and dur_delta > 10:
        total = min(total, 0.84)

    return total, {
        "title": round(title, 3), "artist": round(artist, 3),
        "duration_tier": dur, "album_bonus": album, "penalty": penalty,
        "total": round(total, 3),
    }


def library_match(sp: dict, index, threshold: float = 0.80, accept: Optional[Callable] = None) -> Optional[str]:
    """Return the path of a library track matching this Spotify track, or None.

    `sp` needs title/artist/album/duration_ms/isrc (+ norm_title/norm_artist for the
    SQL prefilter). A ledger-stamped spotify_track_id wins outright (a file we filed
    ourselves and that still exists), then ISRC-equal, then the best fuzzy score must
    reach `threshold`. ``accept`` may turn down a file found by name (given its row). `index` is a LibraryIndex (or anything with the same three
    lookups).
    """
    sid = (sp.get("spotify_track_id") or "").strip()
    if sid:
        hits = index.find_by_spotify_id(sid)
        if hits:
            return hits[0]["file_path"]

    isrc = (sp.get("isrc") or "").strip()
    if isrc:
        hits = index.find_by_isrc(isrc)
        if hits:
            return hits[0]["file_path"]

    norm_artist = sp.get("norm_artist") or normalize_artist(sp.get("artist"))
    norm_title = sp.get("norm_title") or normalize_title(sp.get("title"))
    candidates = index.find_candidates(norm_artist, norm_title)

    best_path, best_score = None, 0.0
    for cand in candidates:
        if accept and not accept(cand):
            continue
        s, _ = score(sp, cand)
        if s > best_score:
            best_score, best_path = s, cand["file_path"]
    return best_path if best_score >= threshold else None


def _spot(t: dict) -> Optional[tuple]:
    return (t.get("disc_no") or 1, t["track_no"]) if t.get("track_no") else None


def two_places(a: dict, b: dict) -> bool:
    """Two different places on one album: not the same song, whatever they are called ("Intro", "Interlude")."""
    x, y = ((t.get("album") or "").strip().casefold() for t in (a, b))
    return bool(x) and x == y and None not in (_spot(a), _spot(b)) and _spot(a) != _spot(b)


def other_song(a: dict, b: dict) -> bool:
    """Of one artist and with one title, but not the same song: two places on one album whose lengths differ too (a file
    may be numbered another way than the catalogue does it)."""
    return two_places(a, b) and bool(a.get("duration_ms") and b.get("duration_ms")) \
        and abs(a["duration_ms"] - b["duration_ms"]) > 3000


def same_album(a: Optional[str], b: Optional[str]) -> bool:
    """Two album names are the same release (normalised, or nearly equal)."""
    return _album_bonus(a, b) == 1.0


def confident_match(wanted: dict, found: dict, threshold: float = 0.9) -> bool:
    """``found`` is surely the track ``wanted`` asks for, so its details may fill ``wanted``'s blanks.

    The full score must reach ``threshold``. A request that is only a title and an artist (no
    duration, no album: a request from another app, or one typed by hand) can never score that
    high, because the missing duration and album hold the score near 0.77. For those, an exact
    title (normalised), a near-exact artist (one typo, as in "Megadeath") and no variant mismatch
    (live, remix, demo...) are enough."""
    total, parts = score(wanted, found)
    if total >= threshold - 1e-9:        # 0.4 + 0.3 + 0.2 adds up to 0.8999999999999999
        return True
    if wanted.get("duration_ms") or wanted.get("album"):
        return False
    return (parts.get("title", 0) >= 0.95 and parts.get("artist", 0) >= 0.9
            and not parts.get("penalty"))
