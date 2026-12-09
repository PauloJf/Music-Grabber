"""Wrapped: the ListenBrainz client, the listen cache, the year's numbers, when a year opens, and the API."""

from datetime import datetime, timezone

import pytest
import test_api
from test_accounts import bearer, setup_admin

from music_grabber import listenbrainz as lbmod
from music_grabber.listenbrainz import ListenBrainz, ListenBrainzError, clean_user, flatten
from music_grabber.stats import STATS_TZ
from music_grabber.wrapped import WrappedService, compute, is_open, window

app_ops = test_api.app_ops


def ts(*a) -> int:
    return int(datetime(*a, tzinfo=STATS_TZ).timestamp())


def lst(at, title="Song", artist="Artist", release="Album", msid=None, ms=200_000, isrc="", credits=None, caa=None, mbid=None):
    mapping = {}
    if credits or mbid:
        mapping["artists"] = [{"artist_credit_name": c, "artist_mbid": mbid or ""} for c in credits or [artist]]
    if caa:
        mapping.update(caa_id=caa, caa_release_mbid="rel-" + str(caa), recording_mbid="rec-1")
    return {"listened_at": at, "recording_msid": msid or f"m{at}-{title}",
            "track_metadata": {"artist_name": artist, "track_name": title, "release_name": release,
                               "additional_info": {"duration_ms": ms, "isrc": isrc} if ms else {"isrc": isrc},
                               **({"mbid_mapping": mapping} if mapping else {})}}


class FakeLB:
    """Pages listens like ListenBrainz: newest first, strictly before max_ts."""

    def __init__(self, listens, years=None, page=1000):
        self.data, self.years, self.page, self.calls = list(listens), years, page, []

    def listens(self, user, max_ts, count=1000):
        self.calls.append(max_ts)
        if user == "ghost":
            raise ListenBrainzError("no such user", not_found=True)
        hits = sorted((x for x in self.data if x["listened_at"] < max_ts), key=lambda x: -x["listened_at"])
        return [flatten(x) for x in hits[:self.page]]

    listeners: dict = {}
    similar: list = []

    def artist_listeners(self, mbid, range_):
        self.calls.append(("listeners", mbid, range_))
        return self.listeners.get(mbid)

    def similar_users(self, user):
        return self.similar

    metadata: dict = {}
    recordings: dict = {}

    def recording_metadata(self, mbids):
        self.calls.append(("metadata", tuple(mbids)))
        return {m: self.metadata[m] for m in mbids if m in self.metadata}

    def user_recordings(self, user, range_, count=100):
        self.calls.append(("recordings", user, range_))
        return self.recordings.get(user)

    def listen_years(self, user, tz):
        if user == "ghost":
            raise ListenBrainzError("no such user", not_found=True)
        return self.years


def service(db, lb, now):
    clock = {"now": now}
    svc = WrappedService(db, lb=lb, clock=lambda: clock["now"], spawn=lambda fn: fn())
    return svc, clock


@pytest.fixture
def db(app_ops):
    return app_ops[1].db


# ── the client ────────────────────────────────────────────────────────────────
class Resp:
    def __init__(self, status, body=None, headers=None):
        self.status_code, self._body, self.headers = status, body, headers or {}

    def json(self):
        return self._body


def test_client_pages_listens_and_waits_out_429(monkeypatch):
    monkeypatch.setattr(lbmod, "limiter", type("L", (), {"acquire": lambda self: None})())
    answers = [Resp(429, headers={"X-RateLimit-Reset-In": "3"}), Resp(200, {"payload": {"listens": [lst(100, caa=7)]}})]
    seen, slept = [], []
    get = lambda url, params, headers, timeout: (seen.append((url, params, headers)), answers.pop(0))[1]  # noqa: E731
    rows = ListenBrainz(get=get, sleep=slept.append).listens("Paulo J", 500)
    assert slept == [3.0]
    url, params, headers = seen[-1]
    assert url.endswith("/1/user/Paulo%20J/listens") and params == {"max_ts": 500, "count": 1000}
    assert headers["User-Agent"].startswith("Music-Grabber/")
    assert rows[0]["cover_url"] == "https://coverartarchive.org/release/rel-7/7-250.jpg"
    assert rows[0]["recording_mbid"] == "rec-1" and rows[0]["duration_ms"] == 200_000


def test_client_errors(monkeypatch):
    monkeypatch.setattr(lbmod, "limiter", type("L", (), {"acquire": lambda self: None})())
    with pytest.raises(ListenBrainzError) as e:
        ListenBrainz(get=lambda *a, **k: Resp(404)).listens("x", 1)
    assert e.value.not_found
    with pytest.raises(ListenBrainzError, match="HTTP 500"):
        ListenBrainz(get=lambda *a, **k: Resp(500)).listens("x", 1)
    assert ListenBrainz(get=lambda *a, **k: Resp(204)).listen_years("x", STATS_TZ) is None
    body = {"payload": {"listening_activity": [
        {"from_ts": int(datetime(2025, 1, 1, tzinfo=timezone.utc).timestamp()), "listen_count": 12},
        {"from_ts": int(datetime(2024, 1, 1, tzinfo=timezone.utc).timestamp()), "listen_count": 0}]}}
    assert ListenBrainz(get=lambda *a, **k: Resp(200, body)).listen_years("x", STATS_TZ) == [2025]


def test_user_names():
    assert clean_user("  Paulo_J ") == "Paulo_J"
    assert clean_user("a/b") == "" and clean_user("x" * 65) == "" and clean_user(None) == ""


# ── the numbers ───────────────────────────────────────────────────────────────
def test_compute_tops_streak_repeat_and_grabber():
    raw = [lst(ts(2026, 3, 1, 9), "One", "Dua Lipa", isrc="GB1"),
           lst(ts(2026, 3, 2, 9), "One", "Dua Lipa", isrc="GB1"),
           lst(ts(2026, 3, 2, 10), "One", "Dua Lipa", isrc="GB1"),
           lst(ts(2026, 3, 3, 22), "Duet", "Dua Lipa, Elton John", credits=["Dua Lipa", "Elton John"], caa=5),
           lst(ts(2026, 7, 9, 23, 30), "Other", "Prince", release="", ms=None)]
    rows = sorted((flatten(x) for x in raw), key=lambda r: r["listened_at"])
    art = {"dua lipa": {"dz_id": "9", "image_url": "https://e-cdns-images.dzcdn.net/dua.jpg"}}
    out = compute(rows, 2026, STATS_TZ, art, ({"GB1"}, set()), filed=4)
    assert out["total_listens"] == 5 and out["tracks"] == 3 and out["artists"] == 3 and out["albums"] == 1
    assert out["top_artists"][0] == {"name": "Dua Lipa", "plays": 4, "minutes": 13,
                                     "image_url": "https://e-cdns-images.dzcdn.net/dua.jpg", "dz_id": "9", "mbid": ""}
    assert out["top_tracks"][0]["title"] == "One" and out["top_tracks"][0]["grabbed"] is True
    assert out["top_tracks"][1]["cover_url"].endswith("/rel-5/5-250.jpg")
    assert out["minutes"] == round((4 * 200_000 + 210_000) / 60000) and out["minutes_estimated"] is True   # 1 in 5 had no length
    assert out["streak"] == {"days": 3, "start": "2026-03-01", "end": "2026-03-03"}
    assert out["on_repeat"]["title"] == "One" and out["on_repeat"]["plays"] == 2 and out["on_repeat"]["date"] == "2026-03-02"
    assert out["months"][2] == 4 and out["months"][6] == 1 and out["busiest_day"] == {"date": "2026-03-02", "plays": 2}
    assert out["first_listen"]["title"] == "One" and out["first_day"] == "2026-03-01" and out["last_day"] == "2026-07-09"
    assert out["grabber"] == {"filed": 4, "plays": 3, "tracks": 1, "top_tracks": 1}
    assert out["daypart"] == "morning" and out["peak_hour"] == 9


def test_compute_empty_year():
    assert compute([], 2025) == {"year": 2025, "total_listens": 0, "grabber": {"filed": 0, "plays": 0, "tracks": 0}}


def test_the_current_year_opens_on_the_first_of_december():
    assert not is_open(2026, datetime(2026, 11, 30, 23, 0, tzinfo=timezone.utc))      # 23:00 UTC = 23:00 Lisbon
    assert is_open(2026, datetime(2026, 12, 1, 0, 30, tzinfo=STATS_TZ))
    assert is_open(2025, datetime(2026, 3, 1, tzinfo=timezone.utc))


# ── fetching and caching ──────────────────────────────────────────────────────
def test_full_pass_pages_keeps_the_year_and_shares_a_second(db):
    same = ts(2026, 6, 1, 12)
    raw = [lst(ts(2025, 12, 31, 23), "Old"), lst(ts(2027, 1, 1, 0, 5), "Future"), lst(ts(2026, 7, 1, 9), "Jul")]
    raw += [lst(same, f"S{i}") for i in range(2)] + [lst(ts(2026, 5, d, 8), f"May{d}") for d in range(1, 6)]
    lb = FakeLB(raw, page=2)                     # the first page ends half-way through the shared second
    svc, _ = service(db, lb, datetime(2026, 12, 7, tzinfo=timezone.utc))
    out = svc.year("paulo", 2026)
    assert out["state"] == "ready" and out["wrapped"]["total_listens"] == 8
    assert {r["title"] for r in db.lb_listens("paulo", *[int(d.timestamp()) for d in window(2026)])} >= {"S0", "S1", "Jul"}
    assert db.lb_year("paulo", 2026)["complete"] == 1 and db.lb_year("paulo", 2026)["final"] == 0


def test_topup_fetches_only_newer_and_a_daily_pass_prunes(db):
    raw = [lst(ts(2026, 12, 1, 10), "A"), lst(ts(2026, 12, 2, 10), "B")]
    lb = FakeLB(raw)
    svc, clock = service(db, lb, datetime(2026, 12, 3, tzinfo=timezone.utc))
    assert svc.year("paulo", 2026)["wrapped"]["total_listens"] == 2
    calls = len(lb.calls)
    assert svc.year("paulo", 2026)["wrapped"]["total_listens"] == 2 and len(lb.calls) == calls   # fresh: no call
    lb.data.append(lst(ts(2026, 12, 3, 0, 30), "C"))
    clock["now"] = datetime(2026, 12, 3, 1, tzinfo=timezone.utc)              # 1 h later: a top-up
    assert svc.year("paulo", 2026)["wrapped"]["total_listens"] == 3
    lb.data = [x for x in lb.data if x["track_metadata"]["track_name"] != "A"]    # deleted on ListenBrainz
    clock["now"] = datetime(2026, 12, 4, 2, tzinfo=timezone.utc)              # a day later: a full pass
    assert svc.year("paulo", 2026)["wrapped"]["total_listens"] == 2


def test_a_past_year_is_frozen_after_its_first_week(db):
    lb = FakeLB([lst(ts(2025, 5, 1, 10))])
    svc, clock = service(db, lb, datetime(2026, 2, 1, tzinfo=timezone.utc))
    assert svc.year("paulo", 2025)["final"] is True
    calls = len(lb.calls)
    clock["now"] = datetime(2026, 9, 1, tzinfo=timezone.utc)
    svc.year("paulo", 2025)
    assert len(lb.calls) == calls


def test_a_failed_first_pass_reports_the_error(db):
    svc, _ = service(db, FakeLB([]), datetime(2026, 12, 7, tzinfo=timezone.utc))
    out = svc.year("ghost", 2026)
    assert out["state"] == "error" and "no such user" in out["error"]


def test_years_join_listenbrainz_and_the_cache_and_hide_an_unopened_year(db):
    svc, clock = service(db, FakeLB([], years=[2024, 2026]), datetime(2026, 11, 20, tzinfo=timezone.utc))
    db.lb_set_year("paulo", 2023, complete=1)
    out = svc.years("paulo")
    assert out["years"] == [2024, 2023] and out["current_open"] is False and out["current_opens"] == "2026-12-01"
    clock["now"] = datetime(2026, 12, 1, 9, tzinfo=timezone.utc)
    assert svc.years("paulo")["years"] == [2026, 2024, 2023]


# ── Ops and the API ───────────────────────────────────────────────────────────
@pytest.fixture
def signed_in(app_ops):
    app, ops = app_ops
    client = app.test_client()
    token = setup_admin(client)
    raw = [lst(ts(2026, 12, 2, 10), "Song", "Artist"), lst(ts(2025, 4, 2, 10), "Older", "Artist")]
    ops._wrapped, clock = service(ops.db, FakeLB(raw, years=[2025]), datetime(2026, 12, 7, tzinfo=timezone.utc))
    return client, bearer(token), ops, clock


def test_api_flow(signed_in):
    client, h, ops, clock = signed_in
    r = client.get("/api/wrapped", headers=h)
    assert r.status_code == 200 and r.json["listenbrainz_user"] == "" and r.json["years"] == []
    assert client.get("/api/wrapped/2026", headers=h).json["error"] == "no_listenbrainz_user"
    assert client.patch("/api/me/prefs", json={"listenbrainz_user": "bad/name"}, headers=h).status_code == 400
    assert client.patch("/api/me/prefs", json={"listenbrainz_user": " paulo "}, headers=h).json["prefs"]["listenbrainz_user"] == "paulo"
    assert client.get("/api/wrapped", headers=h).json["years"] == [2026, 2025]
    r = client.get("/api/wrapped/2026", headers=h)
    assert r.status_code == 200 and r.json["state"] == "ready" and r.json["wrapped"]["top_tracks"][0]["title"] == "Song"
    assert client.post("/api/wrapped/2025/refresh", headers=h).json["wrapped"]["total_listens"] == 1
    assert client.get("/api/wrapped/abc", headers=h).json["error"] == "invalid_year"
    assert client.get("/api/wrapped/2031", headers=h).status_code == 404
    clock["now"] = datetime(2026, 11, 2, tzinfo=timezone.utc)
    r = client.get("/api/wrapped/2026", headers=h)
    assert r.status_code == 409 and r.json["error"] == "not_yet" and r.json["opens"] == "2026-12-01"
    assert client.patch("/api/me/prefs", json={"listenbrainz_user": ""}, headers=h).json["prefs"].get("listenbrainz_user") is None


def test_an_unknown_listenbrainz_user_is_a_404(signed_in):
    client, h, ops, _ = signed_in
    client.patch("/api/me/prefs", json={"listenbrainz_user": "ghost"}, headers=h)
    assert client.get("/api/wrapped", headers=h).json["error"] == "listenbrainz_user_unknown"


# ── the social part: fan ranks, similar users, people here ───────────────────
def test_fan_rank_similar_users_and_an_old_cache_is_read_again(db):
    raw = [lst(ts(2026, 3, d, 9), f"T{d}", "Argy", mbid="argy-mbid") for d in range(1, 6)]
    raw += [lst(ts(2026, 4, 1, 9), "X", "Anyma", mbid="anyma-mbid")]
    lb = FakeLB(raw)
    lb.listeners = {"argy-mbid": {"listeners": [{"user_name": "a", "listen_count": 99}, {"user_name": "b", "listen_count": 50},
                                                 {"user_name": "Paulo", "listen_count": 5}], "total_listen_count": 100, "total_user_count": 871},
                    "anyma-mbid": {"listeners": [{"user_name": "z", "listen_count": 9}], "total_listen_count": 50, "total_user_count": 40}}
    lb.similar = [{"user_name": "twin", "similarity": 0.24}]
    svc, _ = service(db, lb, datetime(2026, 12, 7, tzinfo=timezone.utc))
    social = svc.year("paulo", 2026)["wrapped"]["social"]
    assert social["fan"] == {"name": "Argy", "mbid": "argy-mbid", "rank": 3, "listeners": 871, "plays": 5, "share": 0.05,
                             "range": "this_year"}
    assert social["similar_users"] == [{"user_name": "twin", "similarity": 0.24}] and social["range"] == "this_year"
    assert ("listeners", "anyma-mbid", "this_year") in lb.calls
    db.lb_set_year("paulo", 2026, version=1)                    # a cache from before MBIDs were kept
    calls = len(lb.calls)
    svc.year("paulo", 2026)
    assert len(lb.calls) > calls and db.lb_year("paulo", 2026)["version"] == 2
    assert svc.stats_range(2025) == "year" and svc.stats_range(2019) == "all_time"


def test_pick_fan_falls_back_to_the_biggest_share():
    from music_grabber.wrapped import pick_fan
    assert pick_fan([{"name": "A", "rank": None, "share": 0.01}, {"name": "B", "rank": None, "share": 0.2}])["name"] == "B"
    assert pick_fan([{"name": "A", "rank": None, "share": None}]) is None


def test_household_taste_match(db):
    mine = [lst(ts(2026, 5, 1, h), f"S{h}", "Argy") for h in range(6)] + [lst(ts(2026, 5, 2, 9), "Z", "Prince")]
    theirs = [lst(ts(2026, 6, 1, h), f"S{h}", "Argy", msid=f"x{h}") for h in range(3)] + [lst(ts(2026, 6, 2, 9), "Q", "Bach")]
    lb = FakeLB([])
    svc, _ = service(db, lb, datetime(2026, 12, 7, tzinfo=timezone.utc))
    db.lb_save_listens("ana_lb", [flatten(x) for x in theirs])
    db.lb_set_year("ana_lb", 2026, complete=1, version=2, full_at="2026-12-07T00:00:00+00:00", synced_at="2026-12-07T00:00:00+00:00")
    lb.data = mine
    out = svc.year("paulo", 2026, others=[("ana", "ana_lb"), ("bob", "bob_lb"), ("me-again", "PAULO")])
    match = out["wrapped"]["social"]["household"]
    assert [m["account"] for m in match] == ["ana"] and match[0]["shared"] == ["Argy"] and 0.8 < match[0]["similarity"] < 1
    assert db.lb_year("bob_lb", 2026) is not None               # bob's year started reading for a later visit


def test_media_finds_previews_and_photos(signed_in, monkeypatch):
    from music_grabber import deezer_catalog
    client, h, ops, _ = signed_in
    client.patch("/api/me/prefs", json={"listenbrainz_user": "paulo"}, headers=h)
    asked = []

    def search(kind, query, limit=25):
        asked.append((kind, query))
        if kind == "track":
            return [{"dz_id": "5", "title": "Song", "artist": "Artist", "preview_url": "https://cdns-preview-1.dzcdn.net/x.mp3",
                     "cover_url": "https://e-cdns-images.dzcdn.net/c.jpg"}]
        return [{"dz_id": "7", "name": "Artist", "image_url": "https://e-cdns-images.dzcdn.net/a.jpg"}]
    monkeypatch.setattr(deezer_catalog, "search", search)
    r = client.get("/api/wrapped/2026/media", headers=h).json
    assert r["tracks"][0]["preview_url"].endswith("x.mp3") and r["artists"][0] == {"name": "Artist", "dz_id": "7",
                                                                                    "image_url": "https://e-cdns-images.dzcdn.net/a.jpg"}
    assert asked[0] == ("track", 'artist:"Artist" track:"Song"')
    client.get("/api/wrapped/2026/media", headers=h)
    assert len(asked) == 2                                      # kept, not asked again


def test_media_falls_back_to_a_plain_search_that_must_match(signed_in, monkeypatch):
    from music_grabber import deezer_catalog
    client, h, ops, _ = signed_in
    client.patch("/api/me/prefs", json={"listenbrainz_user": "paulo"}, headers=h)
    hit = lambda title, artist: {"dz_id": "5", "title": title, "artist": artist, "preview_url": f"https://cdns-preview-1.dzcdn.net/{title}.mp3"}
    plain = {"Artist Song": [hit("Songbird", "Artist"), hit("Song", "Artist")]}
    asked = []

    def search(kind, query, limit=25):
        asked.append(query)
        return [] if query.startswith("artist:") else plain.get(query, [hit("Other", "Someone")])
    monkeypatch.setattr(deezer_catalog, "search", search)
    r = client.get("/api/wrapped/2026/media", headers=h).json
    assert asked[:2] == ['artist:"Artist" track:"Song"', "Artist Song"]
    assert r["tracks"][0]["preview_url"].endswith("/Song.mp3")
    ops._media.clear(); plain.clear()
    r = client.get("/api/wrapped/2026/media", headers=h).json
    assert r["tracks"][0]["preview_url"] == ""                 # a wrong song is worse than silence


# ── the top tracks, matched to the library for the player ────────────────────
def test_rank_tracks_merges_spellings_and_keeps_what_a_match_needs():
    from music_grabber.wrapped import rank_tracks
    rows = [{"listened_at": i, "title": t, "artist": a, "release": "Alb", "isrc": isrc, "duration_ms": 180_000}
            for i, (t, a, isrc) in enumerate([("Song", "Artist", "ISRC1"), ("song", "artist", ""), ("Song", "Artist", "ISRC1"),
                                              ("Other", "B", ""), ("Third", "C", "")])]
    out = rank_tracks(rows, 2)
    assert [(t["title"], t["plays"]) for t in out] == [("Song", 3), ("Other", 1)]
    assert out[0]["isrc"] == "ISRC1" and out[0]["album"] == "Alb" and out[0]["duration_ms"] == 180_000


def test_top_tracks_are_matched_to_the_library_and_the_missing_ones_listed(app_ops):
    from music_grabber.text import normalize_artist, normalize_title
    app, ops = app_ops
    client = app.test_client()
    h = bearer(setup_admin(client))
    raw = ([lst(ts(2026, 12, 2, 10, i), "Song", "Artist", isrc="ISRC1") for i in range(3)]
           + [lst(ts(2026, 12, 3, 10, i), "Fuzzy One (Remastered)", "The Band", release="Rec") for i in range(2)]
           + [lst(ts(2026, 12, 4, 10), "Gone", "Nobody")])
    ops._wrapped, _ = service(ops.db, FakeLB(raw, years=[]), datetime(2026, 12, 7, tzinfo=timezone.utc))
    lib = [("Artist/Album/01 Song.flac", "Song", "Artist", "ISRC1"), ("Band/Rec/02 Fuzzy.flac", "Fuzzy One", "The Band", "")]
    ops.db.library_upsert([{"path": p, "change_token": "1", "source": "fs", "title": t, "artist": a, "album": "Rec",
                            "duration_ms": 200_000, "isrc": i, "norm_title": normalize_title(t), "norm_artist": normalize_artist(a)}
                           for p, t, a, i in lib])
    client.patch("/api/me/prefs", json={"listenbrainz_user": "paulo"}, headers=h)
    r = client.get("/api/wrapped/2026/top-tracks", headers=h)
    assert r.status_code == 200, r.json
    d = r.json
    assert d["state"] == "ready" and (d["found"], d["missing"]) == (2, 1)
    assert [(t["rank"], t["title"], t["plays"]) for t in d["tracks"]] == [(1, "Song", 3), (2, "Fuzzy One (Remastered)", 2), (3, "Gone", 1)]
    assert d["tracks"][0]["play"]["path"] == "Artist/Album/01 Song.flac"
    assert d["tracks"][1]["play"]["path"] == "Band/Rec/02 Fuzzy.flac"
    assert d["tracks"][2]["play"] is None
    assert len(client.get("/api/wrapped/2026/top-tracks?n=1", headers=h).json["tracks"]) == 1
    assert client.get("/api/wrapped/2026/top-tracks?n=x", headers=h).json["error"] == "invalid_count"
    assert client.get("/api/wrapped/2031/top-tracks", headers=h).status_code == 404
