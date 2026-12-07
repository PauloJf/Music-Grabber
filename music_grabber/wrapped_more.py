"""Wrapped's extra cards: sessions, discoveries, sonic age, genres, languages, places and a soulmate song.

Pure functions over the cached listens plus what ListenBrainz and MusicBrainz said about the recordings (see
``WrappedService._enrich``). A card whose data covers too little of the year is left out (None) rather than shown
on a guess; each one says how much of your listening it covers.
"""

import math
from collections import Counter
from datetime import datetime
from typing import Optional

from .text import normalize_artist, normalize_title

SESSION_GAP = 30 * 60                # a pause longer than this (after the track ended) starts a new session
DEFAULT_S = 210                      # a listen without a duration counts as 3.5 minutes (as in wrapped.compute)
MIN_COVERAGE = 0.2                   # a card needs data for at least this share of your plays
MIN_PLAYS = 20
REMINISCENCE_AGE = 18                # sonic age: we love the music from when we were about 18
METADATA_MAX = 3000                  # recordings looked up per year, most played first
LANGUAGE_RELEASES = 60               # releases whose language is looked up per year, most played first
LANGUAGES = {
    "eng": "English", "por": "Portuguese", "spa": "Spanish", "fra": "French", "deu": "German", "ita": "Italian",
    "nld": "Dutch", "swe": "Swedish", "nor": "Norwegian", "dan": "Danish", "fin": "Finnish", "isl": "Icelandic",
    "pol": "Polish", "ces": "Czech", "rus": "Russian", "ukr": "Ukrainian", "tur": "Turkish", "ell": "Greek",
    "jpn": "Japanese", "kor": "Korean", "zho": "Chinese", "cmn": "Mandarin", "yue": "Cantonese", "hin": "Hindi",
    "ara": "Arabic", "heb": "Hebrew", "fas": "Persian", "cat": "Catalan", "glg": "Galician", "eus": "Basque",
    "gle": "Irish", "cym": "Welsh", "ron": "Romanian", "hun": "Hungarian", "srp": "Serbian", "hrv": "Croatian",
    "lat": "Latin", "swa": "Swahili", "yor": "Yoruba", "tha": "Thai", "vie": "Vietnamese", "ind": "Indonesian",
    "tgl": "Tagalog", "kat": "Georgian", "hye": "Armenian", "afr": "Afrikaans", "zul": "Zulu", "mul": "Several",
}
NO_LYRICS = "zxx"


# ── from the listens alone ──────────────────────────────────────────────────────────────
def sessions(rows: list[dict], tz) -> Optional[dict]:
    """The longest stretch of listening without a long pause, and when you listen: nights and weekends."""
    if len(rows) < 2:
        return None
    rows = sorted(rows, key=lambda r: r["listened_at"])
    best = (0, 0, 0)                                    # (seconds, plays, start)
    start, plays, end = rows[0]["listened_at"], 0, rows[0]["listened_at"]
    for r in rows:
        at = r["listened_at"]
        if at - end > SESSION_GAP:
            best = max(best, (end - start, plays, start))
            start, plays = at, 0
        plays += 1
        end = max(end, at + ((r.get("duration_ms") or 0) // 1000 or DEFAULT_S))
    best = max(best, (end - start, plays, start))
    hours = [datetime.fromtimestamp(r["listened_at"], tz) for r in rows]
    night = sum(1 for h in hours if h.hour < 5)
    weekend = sum(1 for h in hours if h.weekday() >= 5)
    return {"longest_minutes": round(best[0] / 60), "longest_plays": best[1],
            "longest_date": datetime.fromtimestamp(best[2], tz).date().isoformat(),
            "night_share": round(night / len(rows), 3), "weekend_share": round(weekend / len(rows), 3)}


def _artist_keys(r: dict) -> list[tuple[str, str]]:
    names = [c for c in (r.get("credits") or "").split("\x1f") if c] or [r.get("artist") or ""]
    return [(normalize_artist(n) or n.casefold(), n) for n in names if n]


def discoveries(rows: list[dict], before: list[dict], top: int = 5) -> dict:
    """Artists you played this year and never before (``before``: every earlier listen)."""
    known = {k for r in before for k, _ in _artist_keys(r)}
    plays, days, shown = Counter(), {}, {}
    for r in rows:
        for k, n in _artist_keys(r):
            if k in known:
                continue
            plays[k] += 1
            shown.setdefault(k, n)
            days.setdefault(k, set()).add(r["listened_at"] // 86400)
    artists = len({k for r in rows for k, _ in _artist_keys(r)})
    ranked = sorted(plays, key=lambda k: (-plays[k], k))
    return {"new_artists": len(plays), "share": round(len(plays) / artists, 3) if artists else 0.0,
            "regulars": sum(1 for k in plays if len(days[k]) >= 3),
            "top": [{"name": shown[k], "plays": plays[k]} for k in ranked[:top]]}


# ── from recording metadata ─────────────────────────────────────────────────────────────
def compact(meta: dict) -> dict:
    """What Wrapped keeps of one recording's ListenBrainz metadata: release year and MBID, the first artist's area,
    and up to three genres (MusicBrainz genres only, not free tags: the recording's, else the album's, else the
    artist's)."""
    tags = meta.get("tag") or {}
    genres: list = []
    for level in ("recording", "release_group", "artist"):
        found = sorted((t for t in tags.get(level) or [] if t.get("genre_mbid") and t.get("tag")),
                       key=lambda t: -(t.get("count") or 0))
        if found:
            genres = list(dict.fromkeys(str(t["tag"]) for t in found))[:3]
            break
    release = meta.get("release") or {}
    artists = (meta.get("artist") or {}).get("artists") or []
    year = release.get("year")
    return {"year": int(year) if isinstance(year, int) or str(year or "").isdigit() else None,
            "release": str(release.get("mbid") or ""), "area": str((artists[0] if artists else {}).get("area") or ""),
            "genres": genres}


def _shares(counter: Counter, total: int, n: int) -> list[dict]:
    return [{"name": k, "plays": v, "share": round(v / total, 3)} for k, v in
            sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[:n]]


def _enough(covered: int, total: int) -> bool:
    return covered >= MIN_PLAYS and total > 0 and covered / total >= MIN_COVERAGE


def genre_type(effective: float) -> str:
    """A name for how spread out your genres are (the effective number of genres: exp of their entropy)."""
    return "devoted" if effective < 4 else "curious" if effective < 10 else "explorer" if effective < 20 else "omnivore"


def genres(rows: list[dict], recs: dict) -> Optional[dict]:
    counts, covered = Counter(), 0
    for r in rows:
        g = (recs.get(r.get("recording_mbid") or "") or {}).get("genres") or []
        if g:
            covered += 1
            for name in g:
                counts[name] += 1 / len(g)
    if not _enough(covered, len(rows)):
        return None
    total = sum(counts.values())
    effective = math.exp(-sum(v / total * math.log(v / total) for v in counts.values()))
    top = [{"name": k, "share": round(v / total, 3)} for k, v in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:5]]
    return {"count": len(counts), "top": top, "effective": round(effective, 1), "type": genre_type(effective),
            "coverage": round(covered / len(rows), 3)}


def sonic(rows: list[dict], recs: dict, year: int) -> Optional[dict]:
    """Your sonic age: how old you'd be if your music came out when you were 18 (the year you played, minus the
    middle release year of your plays, plus 18), and the decades it came from."""
    years = sorted(y for r in rows if (y := (recs.get(r.get("recording_mbid") or "") or {}).get("year"))
                   and 1900 <= y <= year)
    if not _enough(len(years), len(rows)):
        return None
    median = years[len(years) // 2]
    decades = Counter(f"{y // 10 * 10}s" for y in years)
    return {"age": max(0, year - median) + REMINISCENCE_AGE, "median_year": median,
            "decades": _shares(decades, len(years), 4), "oldest": years[0], "coverage": round(len(years) / len(rows), 3)}


def places(rows: list[dict], recs: dict) -> Optional[dict]:
    """Where the artists you played come from (MusicBrainz areas: a country, sometimes a city)."""
    areas = Counter(a for r in rows if (a := (recs.get(r.get("recording_mbid") or "") or {}).get("area")))
    covered = sum(areas.values())
    if not _enough(covered, len(rows)):
        return None
    return {"count": len(areas), "top": _shares(areas, covered, 5), "coverage": round(covered / len(rows), 3)}


def release_plays(rows: list[dict], recs: dict) -> Counter:
    """Plays per release MBID (to pick whose language to look up)."""
    return Counter(rel for r in rows if (rel := (recs.get(r.get("recording_mbid") or "") or {}).get("release")))


def languages(rows: list[dict], recs: dict, langs: dict) -> Optional[dict]:
    """The languages your albums are sung in (MusicBrainz's language of each release; your most played albums)."""
    counts, covered = Counter(), 0
    for rel, n in release_plays(rows, recs).items():
        code = langs.get(rel)
        if code:
            counts[code] += n
            covered += n
    if not _enough(covered, len(rows)):
        return None
    sung = {k: v for k, v in counts.items() if k not in (NO_LYRICS, "mul")}
    top = [{"code": d["name"], "name": LANGUAGES.get(d["name"], d["name"]), "share": d["share"]}
           for d in _shares(Counter(sung), covered, 5)]
    return {"count": len(sung), "top": top, "instrumental_share": round(counts.get(NO_LYRICS, 0) / covered, 3),
            "coverage": round(covered / len(rows), 3)}


# ── from your taste twin ────────────────────────────────────────────────────────────────
def soulmate(twin: dict, recordings: list[dict], rows: list[dict]) -> Optional[dict]:
    """The song your closest ListenBrainz neighbour played most that you never played this year."""
    mine = {r.get("recording_mbid") for r in rows if r.get("recording_mbid")}
    pairs = {(normalize_artist(r.get("artist") or ""), normalize_title(r.get("title") or "")) for r in rows}
    for rec in recordings or []:
        title, artist = str(rec.get("track_name") or ""), str(rec.get("artist_name") or "")
        if not title or (rec.get("recording_mbid") and rec["recording_mbid"] in mine) \
                or (normalize_artist(artist), normalize_title(title)) in pairs:
            continue
        return {"user_name": twin.get("user_name", ""), "similarity": twin.get("similarity"), "title": title,
                "artist": artist, "plays": rec.get("listen_count"), "recording_mbid": rec.get("recording_mbid") or ""}
    return None
