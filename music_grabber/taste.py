"""What someone listens to lately, as a score per artist: the seed of the suggestions. Pure functions, no network.

A play counts fully today and half as much for every ``HALF_LIFE`` days since, so last week's obsession outweighs last
year's. Plays come from ListenBrainz listens (every play has a time) or, without them, from the music server's album
play counts (a count and when it was last played)."""

from datetime import datetime, timezone
from typing import Iterable, Optional

from .text import normalize_artist, normalize_title

PLAY_DAYS = 90                # how far back listens are read
HALF_LIFE = 30.0              # days after which a play counts half
RECENT_LIKE_DAYS = 90         # a like this new counts double
LIKE = {"song": 1, "album": 2, "artist": 3}


def _age_days(stamp, now: datetime) -> Optional[float]:
    """Days since an ISO time (as Subsonic sends) or a Unix time, or None when it is neither."""
    try:
        at = (datetime.fromtimestamp(stamp, timezone.utc) if isinstance(stamp, (int, float))
              else datetime.fromisoformat(str(stamp).replace("Z", "+00:00")))
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        return max(0.0, (now - at).total_seconds() / 86400)
    except (ValueError, OverflowError, OSError):
        return None


def _add(out: dict, artist, plays: int, score: float) -> None:
    norm = normalize_artist(artist)
    if norm:
        a = out.setdefault(norm, {"name": str(artist), "plays": 0, "score": 0.0})
        a["plays"] += plays
        a["score"] += score


def from_listens(rows: Iterable[dict], now: datetime) -> dict:
    """{norm artist: {name, plays, score}} from flattened ListenBrainz listens (the first credited artist gets the play)."""
    out: dict = {}
    for r in rows:
        age = _age_days(r["listened_at"], now)
        if age is not None:
            _add(out, (r.get("credits") or "").split("\x1f")[0] or r.get("artist"), 1, 0.5 ** (age / HALF_LIFE))
    return out


def from_albums(albums: Iterable[dict], now: datetime) -> dict:
    """The same from a music server's album lists. Only the last play has a date, so every play counts as if on that day;
    an album without a date counts half."""
    out, seen = {}, set()
    for a in albums:
        n = a.get("playCount")
        if a.get("id") in seen or not isinstance(n, int) or n <= 0:
            continue
        seen.add(a.get("id"))
        age = _age_days(a.get("played"), now) if a.get("played") else HALF_LIFE
        _add(out, a.get("artist"), n, n * 0.5 ** ((HALF_LIFE if age is None else age) / HALF_LIFE))
    return out


def from_likes(starred: dict, now: datetime) -> dict:
    """{norm artist: weight} from a getStarred2 answer: songs, albums and artists, a recent one counting double."""
    out: dict = {}
    for kind, weight in LIKE.items():
        for x in starred.get(kind) or []:
            norm = normalize_artist(x.get("name") if kind == "artist" else x.get("artist"))
            if norm:
                age = _age_days(x["starred"], now) if x.get("starred") else None
                out[norm] = out.get(norm, 0) + weight * (2 if age is not None and age <= RECENT_LIKE_DAYS else 1)
    return out


def same_song(want: dict, hits: list) -> Optional[dict]:
    """The search hit that is this song (same normalised artist and title), or None: never a guess."""
    key = (normalize_artist(want["artist"]), normalize_title(want["title"]))
    return next((h for h in hits if (normalize_artist(h["artist"]), normalize_title(h["title"])) == key), None)
