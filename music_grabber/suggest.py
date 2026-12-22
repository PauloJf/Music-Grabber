"""Suggestions from what the background pass learned (docs/plans/integration-and-suggestions.md, part 2).

Pure functions over the cache tables: no network here. Everything is weighted by what you play lately, what you liked
and what you own (``weights``). The surfaces:

* **gaps**: albums by artists you own that nothing in your library matches ("you have none of it"), or
  that you own at most half of when Deezer says how long it is;
* **artists you may like**: Deezer's related artists of the artists you listen to, minus anyone you own, know,
  hid or dismissed;
* **songs to try**: picked by the background pass (releases.py) from ListenBrainz's recommendations and Deezer's
  mixes around your top artists;
* **unowned**: artists you play a lot and own nothing of.
"""

import math
from typing import Optional

from .text import normalize_title

SEEDS = 30                    # artists whose "related" lists feed the suggestions
GAPS_PER_ARTIST = 5
PARTIAL_AT_MOST = 0.5         # owned / album length at or below this counts as a partial album
MIN_OWNED_FOR_GAPS = 3
FOLLOW_WEIGHT = 2.0           # an artist you follow, without plays, likes or files
MIN_PLAYS = 5                 # plays that make an artist you own nothing of worth pointing out


def _album_key(title: Optional[str]) -> str:
    return normalize_title(title)


def same_album(a: str, b: str) -> bool:
    """Equal after normalising, or one contains the other (a "Deluxe" or "Remastered" edition)."""
    if not a or not b:
        return False
    return a == b or (min(len(a), len(b)) >= 5 and (a in b or b in a))


def taste(db, user_id: int = 0) -> dict:
    """Starred songs per artist: the account's own Navidrome stars when it has a login there, else the
    installation's (the library login)."""
    return db.artist_taste(user_id if user_id and db.get_user_subsonic(user_id) else 0)


def plays(db, user_id: int = 0) -> dict:
    """Recent plays per artist: the account's own when it has any, else the installation's."""
    return (db.artist_plays(user_id) if user_id else {}) or db.artist_plays(0)


def weights(db, user_id: int = 0) -> list[dict]:
    """Every artist that says something about your taste, heaviest first: [{norm, name, dz_id, weight, why, ...}].
    Recent plays and likes count twice as much as tracks owned; each is damped by log, so one binge or one big
    discography does not drown the rest. ``why`` is the strongest of play, like, own and follow."""
    owned, starred, played = db.library_artist_counts(), taste(db, user_id), plays(db, user_id)
    out, seen = [], set()
    for a in db.mapped_artists():
        parts = {"play": 2 * math.log2(1 + played.get(a["norm"], {}).get("score", 0)),
                 "like": 2 * math.log2(1 + starred.get(a["norm"], 0)),
                 "own": math.log2(1 + owned.get(a["norm"], 0)) if a["active"] else 0}
        w = sum(parts.values())
        if w > 0:
            seen.add(a["dz_id"])
            out.append({**a, "weight": w, "why": max(parts, key=parts.get), "owned": owned.get(a["norm"], 0),
                        "plays": played.get(a["norm"], {}).get("plays", 0)})
    out += [{"norm": "", "name": p["name"], "dz_id": p["dz_artist_id"], "active": 0, "image_url": "", "weight": FOLLOW_WEIGHT,
             "why": "follow", "owned": 0, "plays": 0}
            for p in db.get_artist_prefs(user_id) if p["follow"] and p["dz_artist_id"] not in seen]
    return sorted(out, key=lambda a: -a["weight"])


def seeds(db, limit: int = SEEDS, user_id: int = 0) -> list[dict]:
    """The top of ``weights``: the artists the suggestions grow from."""
    return weights(db, user_id)[:limit]


def unowned(db, user_id: int, limit: int = 12) -> list[dict]:
    """Artists you play (streamed elsewhere, say) with nothing of theirs in the library, the most played first."""
    hidden, dismissed = _hidden(db, user_id), db.dismissed_refs(user_id, "artist")
    rows = [a for a in weights(db, user_id) if a["plays"] >= MIN_PLAYS and not a["owned"]
            and a["dz_id"] not in hidden and a["dz_id"] not in dismissed]
    rows.sort(key=lambda a: -a["plays"])
    return [{"dz_id": a["dz_id"], "name": a["name"], "image_url": "" if a["image_url"] in (None, "-") else a["image_url"],
             "plays": a["plays"]} for a in rows[:limit]]


def songs(db, user_id: int, limit: int = 30) -> list[dict]:
    """The songs the background pass picked, minus what this user hid or dismissed."""
    hidden, dismissed = _hidden(db, user_id), db.dismissed_refs(user_id, "song")
    rows = (db.song_suggestions(user_id) if user_id else []) or db.song_suggestions(0)
    return [r for r in rows if r["dz_id"] not in dismissed and r["artist_id"] not in hidden][:limit]


def _hidden(db, user_id: int) -> set:
    return {p["dz_artist_id"] for p in db.get_artist_prefs(user_id) if p["hide_suggestions"]}


def gaps(db, user_id: int, per_artist: int = GAPS_PER_ARTIST, limit: int = 60) -> list[dict]:
    owned_counts = db.library_artist_counts()
    artists = [a for a in weights(db, user_id) if a["active"] and owned_counts.get(a["norm"], 0) >= MIN_OWNED_FOR_GAPS]
    hidden, dismissed = _hidden(db, user_id), db.dismissed_refs(user_id, "album")
    library = db.library_album_counts([a["norm"] for a in artists])
    out = []
    for a in artists:
        if a["dz_id"] in hidden:
            continue
        have = [(_album_key(alb), n) for alb, n in library.get(a["norm"], {}).items() if alb]
        found = []
        for alb in db.albums_of(a["dz_id"]):
            if alb["kind"] != "album" or alb["dz_album_id"] in dismissed or not alb["norm_title"]:
                continue
            owned = sum(n for key, n in have if same_album(alb["norm_title"], key))
            total = alb["track_count"] or 0
            if owned == 0:
                found.append({**alb, "owned": 0, "state": "missing"})
            elif total and owned / total <= PARTIAL_AT_MOST:
                found.append({**alb, "owned": owned, "state": "partial"})
        found.sort(key=lambda r: r["release_date"] or "", reverse=True)
        out.extend((i, r) for i, r in enumerate(found[:per_artist]))
    # The artists you play and like most first, one album of each before anyone's second (the sort keeps their order).
    out = [r for _, r in sorted(out, key=lambda x: x[0])]
    return [{k: r[k] for k in ("dz_artist_id", "dz_album_id", "title", "release_date", "cover_url", "artist_name",
                               "track_count", "owned", "state")} for r in out[:limit]]


def artists(db, user_id: int, limit: int = 24) -> list[dict]:
    seed = {s["dz_id"]: s for s in seeds(db, user_id=user_id)}
    known = plays(db, user_id)
    have = {a["dz_id"] for a in db.mapped_artists() if a["active"] or known.get(a["norm"], {}).get("plays", 0) >= MIN_PLAYS}
    hidden, dismissed = _hidden(db, user_id), db.dismissed_refs(user_id, "artist")
    followed = {p["dz_artist_id"] for p in db.get_artist_prefs(user_id) if p["follow"]}
    scored: dict[str, dict] = {}
    for r in db.related_of(list(seed)):
        rid = r["rel_id"]
        if rid in have or rid in hidden or rid in dismissed or rid in followed:
            continue
        s = seed[r["dz_artist_id"]]
        cur = scored.setdefault(rid, {"dz_id": rid, "name": r["rel_name"], "image_url": r["image_url"], "fans": r["fans"],
                                      "score": 0.0, "because": []})
        cur["score"] += s["weight"] / (1 + r["rank"] / 4)
        cur["because"].append((s["weight"], s["name"], s["why"]))
    ranked = sorted(scored.values(), key=lambda r: -r["score"])[:limit]
    for r in ranked:
        top = sorted(r["because"], reverse=True)[:2]
        r["because"], r["why"] = [n for _, n, _ in top], top[0][2]
        r["score"] = round(r["score"], 2)
    return ranked
