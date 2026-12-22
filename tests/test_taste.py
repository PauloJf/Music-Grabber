# ruff: noqa: F811
"""Suggestions from recent plays and likes: ListenBrainz listens, the music server's play counts, songs to try."""

from datetime import datetime, timedelta, timezone

import pytest
from test_api import H
from test_releases import CALLS, _fake, env, fake_get  # noqa: F401  (fixtures: the fake Deezer, the app)

from music_grabber import deezer_catalog as dc
from music_grabber import releases as releases_mod
from music_grabber import taste
from music_grabber.listenbrainz import JSPF, ListenBrainz, ListenBrainzError
from music_grabber.subsonic import SubsonicError

NOW = datetime.now(timezone.utc)


def ago(days):
    return (NOW - timedelta(days=days)).isoformat()


def listen(artist, days=1.0, credits=""):
    return {"listened_at": int((NOW - timedelta(days=days)).timestamp()), "artist": artist, "credits": credits}


class FakeLB:
    def __init__(self, rows=(), songs=(), fail=False):
        self.rows, self.songs, self.fail, self.asked = sorted(rows, key=lambda r: -r["listened_at"]), list(songs), fail, []

    def listens(self, user, max_ts, count=1000):
        self.asked.append(user)
        if self.fail:
            raise ListenBrainzError("down")
        return [r for r in self.rows if r["listened_at"] < max_ts][:12]           # twelve a page, to see it turn pages

    def recommended(self, user, limit=50):
        return self.songs


def dz_track(i, artist, artist_id, title):
    return {"id": i, "title": title, "artist": {"id": artist_id, "name": artist}, "album": {"id": 1, "title": "LP"}, "preview": "https://p"}


@pytest.fixture
def deezer(monkeypatch):
    def get(path, params=None):
        if path == "artist/7/radio":
            return {"data": [dz_track(1, "Dua Lipa", 7, "Own artist"), dz_track(2, "Newcomer", 50, "Fresh"), dz_track(3, "Newcomer", 50, "Two"),
                             dz_track(4, "Newcomer", 50, "Three"), dz_track(5, "Prince", 9, "Song 0")]}
        if path == "search/artist" and params["q"] == "Streamed Only":
            return {"data": [{"id": 77, "name": "Streamed Only", "nb_fan": 1}]}
        if path == "artist/77/related":
            return {"data": [{"id": 88, "name": "Neighbour"}]}
        if path == "search":
            return {"data": [dz_track(60, "Tribute Act", 61, "Lydia"), dz_track(62, "Dauwd", 63, "Lydia")]}
        return fake_get(path, params)
    monkeypatch.setattr(dc, "_get", get)


def account(ops, name="ann", lb="ann-lb"):
    uid = ops._make_user(name, "correct horse battery", "user")["id"]
    if lb:
        ops.prefs_update(uid, {"listenbrainz_user": lb})
    return uid


def test_recent_plays_count_more_than_old_ones():
    got = taste.from_listens([listen("New", 0)] + [listen("Old", 90)] * 4, NOW)
    assert got["old"]["plays"] == 4 and got["new"]["score"] > got["old"]["score"]


def test_the_first_credited_artist_gets_the_play():
    assert list(taste.from_listens([listen("Ann feat. Bob", 1, "Ann\x1fBob")], NOW)) == ["ann"]


def test_album_play_counts_decay_from_the_last_play_and_a_repeated_album_counts_once():
    a = {"id": "1", "artist": "New", "playCount": 5, "played": ago(0)}
    got = taste.from_albums([a, a, {"id": "2", "artist": "Old", "playCount": 5, "played": ago(300)},
                             {"id": "3", "artist": "Never", "playCount": 0}, {"id": "4", "artist": "Undated", "playCount": 4}], NOW)
    assert got["new"]["plays"] == 5 and got["old"]["score"] < 0.1 and "never" not in got and got["undated"]["score"] == 2


def test_hearts_on_albums_and_artists_count_and_recent_ones_double():
    got = taste.from_likes({"song": [{"artist": "S", "starred": ago(400)}], "album": [{"artist": "Al", "starred": ago(1)}],
                            "artist": [{"name": "Ar"}]}, NOW)
    assert got == {"s": 1, "al": 4, "ar": 3}


def test_plays_reorder_the_suggestions_and_say_why(env, deezer):
    svc, ops, _ = env
    uid = account(ops)
    svc.releases.lb = FakeLB([listen("Prince", d / 10) for d in range(30)])
    assert svc.releases.refresh()["ok"]
    d = ops.suggestions(uid)
    assert d["based_on"] == {"plays": 30, "source": "listenbrainz", "top": ["Prince"], "likes": False}
    assert d["artists"][0]["because"][0] == "Prince" and d["artists"][0]["why"] == "play"
    assert ops.suggestions(0)["based_on"]["plays"] == 0                     # someone else's plays are not yours


def test_an_artist_you_stream_but_do_not_own_is_pointed_out_and_seeds_suggestions(env, deezer):
    svc, ops, _ = env
    uid = account(ops)
    svc.releases.lb = FakeLB([listen("Streamed Only", d) for d in range(1, 9)])
    svc.releases.refresh()
    d = ops.suggestions(uid)
    assert [(a["name"], a["plays"]) for a in d["played"]] == [("Streamed Only", 8)]
    assert "Neighbour" in [a["name"] for a in d["artists"]] and "Streamed Only" not in [a["name"] for a in d["artists"]]
    ops.suggest_dismiss(uid, "artist", "77")
    assert ops.suggestions(uid)["played"] == []


def test_songs_mix_recommendations_with_your_artists_and_leave_out_what_you_own(env, deezer):
    svc, ops, client = env
    uid = account(ops)
    svc.releases.lb = FakeLB(songs=[{"artist": "Dauwd", "title": "Lydia"}, {"artist": "Nobody", "title": "Unknown"}])
    svc.releases.refresh()
    songs = ops.suggestions(uid)["songs"]
    assert [(s["artist"], s["title"], s["source"]) for s in songs] == [
        ("Dauwd", "Lydia", "listenbrainz"), ("Newcomer", "Fresh", "own"), ("Newcomer", "Two", "own")]     # two per artist
    assert songs[1]["because"] == "Dua Lipa" and songs[0]["state"] == {"kind": "none"}
    ops.suggest_dismiss(uid, "song", "62")
    assert ops.suggest_hidden(uid)["songs"] == [{"dz_id": "62", "title": "Lydia", "artist": "Dauwd"}]
    ops.artist_pref_set(uid, "50", {"hide_suggestions": True, "name": "Newcomer"})
    assert ops.suggestions(uid)["songs"] == []
    assert client.post("/api/suggest/song/62/dismiss", headers=H).json["ok"]


def test_songs_are_picked_once_a_day_and_again_when_the_source_changes(env, deezer):
    svc, ops, _ = env
    uid = account(ops)
    lb = svc.releases.lb = FakeLB()
    svc.db.save_song_suggestions(uid, [{"dz_id": str(i), "source": "own", "because": "", "artist_id": ""} for i in range(20)])
    svc.releases._read_songs({"failed": 0}, False)
    assert len(svc.db.song_suggestions(uid)) == 20
    ops.prefs_update(uid, {"listenbrainz_user": "other"})
    lb.songs = [{"artist": "Dauwd", "title": "Lydia"}]
    svc.releases._read_songs({"failed": 0}, False)
    assert [s["title"] for s in svc.db.song_suggestions(uid)] == ["Lydia"]


def test_one_failed_lookup_does_not_empty_the_songs_and_a_short_list_is_retried_soon(env, deezer, monkeypatch):
    svc, ops, _ = env
    uid = account(ops)
    svc.releases.lb = FakeLB(songs=[{"artist": "Dauwd", "title": "Lydia"}])
    real = dc._get

    def no_mix(path, params=None):
        if path.endswith("/radio"):
            return {"error": {"type": "DataException", "message": "no data", "code": 800}}
        return real(path, params)
    monkeypatch.setattr(dc, "_get", no_mix)
    assert svc.releases.refresh()["ok"] and svc.releases.retry_soon
    assert [s["title"] for s in ops.suggestions(uid)["songs"]] == ["Lydia"]

    asked = []
    def down(path, params=None):
        asked.append(path)
        raise OSError("down")
    monkeypatch.setattr(dc, "_get", down)
    svc.releases.lb.songs = [{"artist": "A", "title": str(i)} for i in range(30)]
    stats = {"failed": 0}
    svc.releases._read_songs(stats, True)
    people = len(svc.releases._people())
    assert stats["failed"] == people and svc.releases.last_error and len(asked) <= 3 * people       # gives up early
    assert [s["title"] for s in ops.suggestions(uid)["songs"]] == ["Lydia"]                          # and keeps the last ones


def test_the_music_server_stands_in_without_listenbrainz_and_a_failure_keeps_the_last_read(env, deezer, monkeypatch):
    svc, ops, _ = env
    uid = account(ops, lb="")
    svc.db.set_user_subsonic(uid, "http://nav", "ann", "pw")
    monkeypatch.setattr(releases_mod, "call", lambda url, ep, params, **kw: {} if ep != "getAlbumList2" else {
        "albumList2": {"album": [{"id": params["type"], "artist": "Prince", "playCount": 7, "played": ago(2)}]}})
    svc.releases.refresh()
    assert ops.suggestions(uid)["based_on"] == {"plays": 14, "source": "server", "top": ["Prince"], "likes": False}

    def down(*a, **k): raise SubsonicError("down")
    monkeypatch.setattr(releases_mod, "call", down)
    svc.releases.refresh()
    assert ops.suggestions(uid)["based_on"]["plays"] == 14
    ops.subsonic_login_remove(uid)
    svc.releases.refresh()
    assert ops.suggestions(uid)["based_on"]["plays"] == 0                   # no source any more: forgotten


def test_switched_off_nothing_is_asked(env, deezer):
    svc, ops, _ = env
    account(ops)
    svc.config.update(suggest_plays=False, suggest_songs=False)
    lb = svc.releases.lb = FakeLB([listen("Prince")])
    svc.releases.refresh()
    assert lb.asked == [] and not ops.suggestions(0)["songs_enabled"]


def test_a_listenbrainz_failure_is_no_disaster(env, deezer):
    svc, ops, _ = env
    account(ops)
    svc.releases.lb = FakeLB(fail=True)
    assert svc.releases.refresh()["ok"]


def _lb(answers):
    class R:
        status_code = 200
        headers = {}
        def __init__(self, data): self.data = data
        def json(self): return self.data
    return ListenBrainz(get=lambda url, **k: R(next(v for p, v in answers.items() if p in url)),
                        post=lambda url, **k: R({"m1": {"artist": {"name": "A"}, "recording": {"name": "One"}}}))


def test_recommended_reads_the_weekly_playlist_or_the_unheard_recommendations(monkeypatch):
    monkeypatch.setattr("music_grabber.listenbrainz.limiter.acquire", lambda: None)
    def created(days):
        return {"playlists": [{"playlist": {"date": ago(days), "identifier": "https://listenbrainz.org/playlist/abc",
                "extension": {JSPF: {"additional_metadata": {"algorithm_metadata": {"source_patch": "weekly-exploration"}}}}}}]}
    recs = {"payload": {"mbids": [{"recording_mbid": "m0", "latest_listened_at": "2025"}, {"recording_mbid": "m1", "latest_listened_at": None}]}}
    answers = {"createdfor": created(3), "/1/playlist/abc": {"playlist": {"track": [{"creator": "Dauwd", "title": "Lydia"}]}}, "/cf/": recs}
    assert _lb(answers).recommended("ann") == [{"artist": "Dauwd", "title": "Lydia"}]
    assert _lb({**answers, "createdfor": created(60)}).recommended("ann") == [{"artist": "A", "title": "One"}]      # stale


def test_a_preview_is_looked_up_when_played(env, monkeypatch):
    _, _, client = env
    monkeypatch.setattr(dc, "track_preview_url", lambda i: f"https://p/{i}")
    assert client.get("/api/browse/track/62/preview", headers=H).json == {"url": "https://p/62"}
