"""Wrapped's extra cards: sessions, discoveries, sonic age, genres, languages, places and the soulmate song; the
ListenBrainz metadata and MusicBrainz language clients; and how the service fetches them once."""

from datetime import datetime, timezone

import pytest
import test_wrapped
from test_wrapped import FakeLB, Resp, service, ts

app_ops, db = test_wrapped.app_ops, test_wrapped.db                                     # the shared fixtures

from music_grabber import listenbrainz as lbmod
from music_grabber import musicbrainz as mbmod
from music_grabber import wrapped_more as more
from music_grabber.listenbrainz import ListenBrainz
from music_grabber.musicbrainz import MusicBrainz, MusicBrainzError
from music_grabber.stats import STATS_TZ

NOW = datetime(2026, 12, 7, tzinfo=timezone.utc)


def row(at, title="Song", artist="Artist", mbid="", ms=200_000, credits=None):
    return {"listened_at": at, "title": title, "artist": artist, "credits": "\x1f".join(credits or [artist]),
            "recording_mbid": mbid, "duration_ms": ms}


def meta(year=None, area="", genres=(), level="recording", release="rel-1"):
    tags = {level: [{"tag": g, "count": 10 - i, "genre_mbid": f"g-{g}"} for i, g in enumerate(genres)] +
            [{"tag": "seen live", "count": 99}]}                                       # a free tag, not a genre
    return {"tag": tags, "release": {"mbid": release, "year": year, "name": "R"},
            "artist": {"artists": [{"name": "A", "area": area}]}}


# ── pure functions ──────────────────────────────────────────────────────────────────────
def test_sessions_break_on_a_long_pause_and_count_nights_and_weekends():
    day = ts(2026, 3, 7, 2)                                                             # a Saturday, 02:00
    rows = [row(day + i * 200) for i in range(10)]                                      # 10 back to back
    rows += [row(day + 10 * 200 + 31 * 60 + 200)]                                       # after a 31 min pause
    rows += [row(ts(2026, 3, 9, 15))]                                                   # a Monday afternoon
    s = more.sessions(rows, STATS_TZ)
    assert s["longest_plays"] == 10 and s["longest_minutes"] == round((9 * 200 + 200) / 60)
    assert s["longest_date"] == "2026-03-07" and s["night_share"] == round(11 / 12, 3) and s["weekend_share"] == round(11 / 12, 3)
    assert more.sessions([row(1)], STATS_TZ) is None


def test_discoveries_are_artists_never_played_before():
    before = [row(1, artist="Old"), row(2, credits=["Older", "Feat"])]
    rows = [row(ts(2026, 1, d), artist="New") for d in (1, 2, 3)] + [row(ts(2026, 1, 1), artist="Old"), row(ts(2026, 2, 1), artist="Once")]
    d = more.discoveries(rows, before)
    assert d["new_artists"] == 2 and d["regulars"] == 1 and d["share"] == round(2 / 3, 3)
    assert d["top"] == [{"name": "New", "plays": 3}, {"name": "Once", "plays": 1}]


def test_compact_keeps_genres_only_and_falls_back_from_recording_to_album_to_artist():
    m = more.compact(meta(1994, "United Kingdom", ["trip hop", "electronic"]))
    assert m == {"year": 1994, "release": "rel-1", "area": "United Kingdom", "genres": ["trip hop", "electronic"]}
    assert more.compact(meta(genres=["rock"], level="artist"))["genres"] == ["rock"]
    assert more.compact({}) == {"year": None, "release": "", "area": "", "genres": []}


def test_genres_sonic_places_and_languages_need_enough_coverage():
    recs = {f"r{i}": more.compact(meta(2000 + i, "Portugal" if i % 2 else "Brazil", ["fado"] if i < 15 else ["pop", "rock"],
                                       release=f"rel-{i % 3}")) for i in range(30)}
    rows = [row(ts(2026, 1, 1) + i, mbid=f"r{i}") for i in range(30)]
    g = more.genres(rows, recs)
    assert g["count"] == 3 and g["top"][0] == {"name": "fado", "share": 0.5} and g["coverage"] == 1.0 and g["type"] == "devoted"
    s = more.sonic(rows, recs, 2026)
    assert s["median_year"] == 2013 and s["age"] == 2026 - 2013 + 18          # 2027-2029 are not counted and s["oldest"] == 2000
    assert {d["name"] for d in s["decades"]} == {"2000s", "2010s", "2020s"}
    p = more.places(rows, recs)
    assert p["count"] == 2 and {t["name"] for t in p["top"]} == {"Portugal", "Brazil"}
    langs = more.languages(rows, recs, {"rel-0": "por", "rel-1": "eng", "rel-2": "zxx"})
    assert langs["count"] == 2 and langs["top"][0]["name"] in ("Portuguese", "English") and langs["instrumental_share"] == round(10 / 30, 3)
    thin = rows + [row(ts(2026, 2, 1) + i) for i in range(200)]                         # mostly unmapped listens
    assert more.genres(thin, recs) is None and more.sonic(thin, recs, 2026) is None and more.places(thin, recs) is None


def test_genre_types_by_spread():
    assert [more.genre_type(x) for x in (2, 6, 15, 40)] == ["devoted", "curious", "explorer", "omnivore"]


def test_soulmate_song_is_one_you_did_not_play():
    rows = [row(1, "Mine", "Me", mbid="m1")]
    recs = [{"track_name": "Mine", "artist_name": "me", "recording_mbid": "other"},          # same song by name
            {"track_name": "Theirs", "artist_name": "Them", "recording_mbid": "t1", "listen_count": 40}]
    assert more.soulmate({"user_name": "twin", "similarity": 0.4}, recs, rows) == {
        "user_name": "twin", "similarity": 0.4, "title": "Theirs", "artist": "Them", "plays": 40, "recording_mbid": "t1"}
    assert more.soulmate({"user_name": "twin"}, recs[:1], rows) is None


# ── clients ─────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def no_wait(monkeypatch):
    free = type("L", (), {"acquire": lambda self: None})()
    monkeypatch.setattr(lbmod, "limiter", free)
    monkeypatch.setattr(mbmod, "limiter", free)


def test_recording_metadata_posts_in_batches_and_user_recordings(no_wait, monkeypatch):
    monkeypatch.setattr(lbmod, "METADATA_BATCH", 2)
    posted = []
    post = lambda url, json, headers, timeout: (posted.append((url, json)), Resp(200, {m: {"release": {}} for m in json["recording_mbids"]}))[1]  # noqa: E731
    got = ListenBrainz(post=post).recording_metadata(["a", "b", "a", "c", ""])
    assert set(got) == {"a", "b", "c"} and [p[1]["recording_mbids"] for p in posted] == [["a", "b"], ["c"]]
    assert posted[0][0].endswith("/1/metadata/recording/") and posted[0][1]["inc"] == "artist tag release"
    body = {"payload": {"recordings": [{"track_name": "T"}]}}
    lb = ListenBrainz(get=lambda url, params, headers, timeout: Resp(200, body) if params["range"] == "year" else Resp(204))
    assert lb.user_recordings("twin", "year") == [{"track_name": "T"}] and lb.user_recordings("twin", "all_time") is None


def test_musicbrainz_release_language(no_wait):
    seen, slept = [], []
    answers = [Resp(503), Resp(200, {"text-representation": {"language": "por", "script": "Latn"}})]
    mb = MusicBrainz(get=lambda url, params, headers, timeout: (seen.append((url, params, headers)), answers.pop(0))[1], sleep=slept.append)
    assert mb.release_language("rel") == "por" and slept == [2.0]
    assert seen[-1][0].endswith("/ws/2/release/rel") and seen[-1][1] == {"fmt": "json"} and "Music-Grabber/" in seen[-1][2]["User-Agent"]
    assert MusicBrainz(get=lambda *a, **k: Resp(404)).release_language("x") is None
    assert MusicBrainz(get=lambda *a, **k: Resp(200, {"text-representation": {}})).release_language("x") is None
    with pytest.raises(MusicBrainzError):
        MusicBrainz(get=lambda *a, **k: Resp(500)).release_language("x")


# ── the service ─────────────────────────────────────────────────────────────────────────
class FakeMB:
    def __init__(self, langs):
        self.langs, self.calls = langs, []

    def release_language(self, mbid):
        self.calls.append(mbid)
        return self.langs.get(mbid)


def lb_listen(at, title, artist, rec):
    return {"listened_at": at, "recording_msid": f"m{at}", "track_metadata": {
        "artist_name": artist, "track_name": title, "release_name": "R", "additional_info": {"duration_ms": 180_000},
        "mbid_mapping": {"recording_mbid": rec, "artists": [{"artist_credit_name": artist, "artist_mbid": ""}]}}}


def test_the_service_looks_everything_up_once_and_fills_the_cards(db):
    raw = [lb_listen(ts(2026, 5, 1 + i % 20, 20) + i, f"S{i}", "Newcomer" if i < 20 else "Veteran", f"rec-{i % 25}") for i in range(40)]
    raw += [lb_listen(ts(2025, 6, 1, 12), "Old", "Veteran", "rec-old")]
    lb = FakeLB(raw, years=[2025, 2026])
    lb.metadata = {f"rec-{i}": meta(1990 + i, "Portugal", ["fado"], release=f"rel-{i % 2}") for i in range(25)}
    lb.similar = [{"user_name": "twin", "similarity": 0.3}]
    lb.recordings = {"twin": [{"track_name": "Their song", "artist_name": "Them", "listen_count": 12}]}
    mb = FakeMB({"rel-0": "por", "rel-1": "eng"})
    svc, _ = service(db, lb, NOW)
    svc.mb = mb
    out = svc.year("paulo", 2026)["wrapped"]["more"]
    assert out["enriching"] is False
    assert out["genres"]["top"] == [{"name": "fado", "share": 1.0}] and out["places"]["top"][0]["name"] == "Portugal"
    assert out["sonic"]["median_year"] >= 1990 and out["languages"]["count"] == 2
    assert out["soulmate"]["title"] == "Their song" and ("recordings", "twin", "this_year") in lb.calls
    assert out["sessions"]["longest_plays"] >= 1
    assert out["discoveries"]["new_artists"] == 1 and out["discoveries"]["top"][0]["name"] == "Newcomer"   # 2025 read for it
    assert db.lb_year("paulo", 2025)["complete"] and not any(c[0] == "listeners" for c in lb.calls if isinstance(c, tuple) and c[2:] == ("year",))
    meta_calls, mb_calls = [c for c in lb.calls if isinstance(c, tuple) and c[0] == "metadata"], list(mb.calls)
    assert sorted(mb.calls) == ["rel-0", "rel-1"]
    db.lb_set_extras("paulo", 2026, {**db.lb_extras("paulo", 2026), "more_version": 0}, "x")   # e.g. after an upgrade
    svc._jobs.clear()
    svc.year("paulo", 2026)
    assert [c for c in lb.calls if isinstance(c, tuple) and c[0] == "metadata"] == meta_calls and mb.calls == mb_calls   # cached


def test_discoveries_wait_for_earlier_years_and_are_off_without_years(db):
    lb = FakeLB([lb_listen(ts(2026, 5, 1, 9), "S", "A", "r")], years=[2024, 2026])
    svc, _ = service(db, lb, NOW)
    svc._spawn = lambda fn: None                                                         # nothing runs in the background
    svc.year("paulo", 2026)                                                              # (the 2026 read does not run either)
    assert svc.discoveries("paulo", 2026, []) == {"pending": True, "years_left": 1}
    lb.years = []
    svc._years.clear()
    assert svc.discoveries("paulo", 2026, []) is None
