"""The web player: song ids, the signed stream relay (Range included), scrobbles and the track lists,
against a loopback fake of Navidrome. Nothing leaves the machine."""

import hashlib

import pytest
from fake_servers import FakeServer, Reply
from test_mirror import failed, ok
from test_ops import FakeClient

from music_grabber.api import create_app
from music_grabber.db import Database
from music_grabber.ops import Ops
from music_grabber.player import INDEX_MIN_GAP, SubsonicPlayer
from music_grabber.sync_engine import GrabberService
from music_grabber.wiring import build_player

TOKEN = "p" * 16 + "-player-token"
H = {"Authorization": f"Bearer {TOKEN}"}
AUDIO = bytes(range(256)) * 4
ROWS = [
    {"path": "Band/LP/01 - One.mp3", "title": "One", "artist": "Band", "album": "LP", "album_artist": "Band", "track_no": 1, "year": 2001},
    {"path": "Band/LP/02 - Two.mp3", "title": "Two", "artist": "Band", "album": "LP", "album_artist": "Band", "track_no": 2, "year": 2001},
    {"path": "Band/New/01 - Fresh.mp3", "title": "Fresh", "artist": "Band", "album": "New", "album_artist": "Band", "track_no": 1, "year": 2020},
    {"path": "Other/Comp/01 - Guest.mp3", "title": "Guest", "artist": "Other, Band", "album": "Comp", "album_artist": "Other", "track_no": 1, "year": 2030},
    {"path": "Solo/X/01 - Unknown.mp3", "title": "Unknown", "artist": "Solo", "album": "X", "album_artist": "Solo", "track_no": 1},
]


class FakeNav:
    """search3 (an empty query pages everything; a query filters titles), stream (with Range) and scrobble."""

    def __init__(self, paths, user_ok=True, accounts=None):
        self.songs = [{"id": f"nd-{i}", "path": p, "title": p.rsplit(" - ", 1)[-1].rsplit(".", 1)[0], "artist": "Band"}
                      for i, p in enumerate(paths)]
        self.user_ok = user_ok
        self.accounts = accounts            # {user: password}: checked against the salted token when set
        self.scrobbles: list = []
        self.starred: dict = {}             # user -> starred songs
        self.lyrics: dict = {}              # song id -> structuredLyrics; None: the call is not offered
        self.lyric_calls = 0
        self.gains: dict = {}               # song id -> OpenSubsonic replayGain
        self.stars: set = set()
        self.ratings: dict = {}

    def handler(self, req):
        q, name = req.query, req.path.rsplit("/", 1)[-1]
        if self.accounts is not None:
            pw = self.accounts.get(q.get("u", ""))
            if pw is None or hashlib.md5((pw + q.get("s", "")).encode()).hexdigest() != q.get("t"):
                return Reply(200, failed(40, "Wrong username or password"))
        if not self.user_ok:
            return Reply(200, failed(40, "Wrong username or password"))
        if name == "ping":
            return ok()
        if name == "getStarred2":
            return ok(starred2={"song": self.starred.get(q.get("u"), [])})
        if name == "search3":
            hits = [s for s in self.songs if q.get("query", "").casefold() in s["title"].casefold()]
            off, n = int(q.get("songOffset", 0)), int(q.get("songCount", 20))
            return ok(searchResult3={"song": hits[off:off + n]})
        if name == "stream":
            if q.get("id") not in {s["id"] for s in self.songs}:
                return Reply(200, failed(70, "not found"))
            rng = req.headers.get("Range", "")
            if rng.startswith("bytes="):
                a, b = rng[6:].split("-")
                a, b = int(a), int(b or len(AUDIO) - 1)
                return Reply(206, raw=AUDIO[a:b + 1], headers={"Content-Type": "audio/mpeg", "Accept-Ranges": "bytes",
                                                              "Content-Range": f"bytes {a}-{b}/{len(AUDIO)}"})
            return Reply(200, raw=AUDIO, headers={"Content-Type": "audio/mpeg", "Accept-Ranges": "bytes"})
        if name == "getLyricsBySongId":
            self.lyric_calls += 1
            if self.lyrics is None:
                return Reply(200, failed(0, "unknown endpoint"))
            return ok(lyricsList={"structuredLyrics": self.lyrics.get(q.get("id"), [])})
        if name == "getSong":
            song = {"id": q["id"], "replayGain": self.gains.get(q["id"], {})}
            if q["id"] in self.stars:
                song["starred"] = "2026-12-10T00:00:00Z"
            if q["id"] in self.ratings:
                song["userRating"] = self.ratings[q["id"]]
            return ok(song=song)
        if name in ("star", "unstar"):
            (self.stars.add if name == "star" else self.stars.discard)(q["id"])
            return ok()
        if name == "setRating":
            self.ratings[q["id"]] = int(q["rating"])
            return ok()
        if name == "scrobble":
            self.scrobbles.append((q["id"], q["submission"]) if self.accounts is None else (q.get("u"), q["id"], q["submission"]))
            return ok()
        return Reply(404, {})


PATHS = [r["path"] for r in ROWS[:4]]                      # Navidrome has every file but Solo's


@pytest.fixture
def nav():
    fake = FakeNav(PATHS)
    with FakeServer(fake.handler) as srv:
        yield fake, srv


def make_app(tmp_path, **cfg):
    config = {"db_path": str(tmp_path / "mg.db"), "music_dir": str(tmp_path / "music"), "provider_order": "ytdlp",
              "output_format": "mp3-128", "auto_accept_threshold": 0.85, "ask_threshold": 0.55,
              "path_template": "{Title}.{ext}", **cfg}
    svc = GrabberService(config, Database(config["db_path"]))
    svc.client = FakeClient()
    svc.sync.client = svc.client
    svc.pool.pipeline.providers = []
    svc.db.library_upsert([{"source": "filesystem", **r} for r in ROWS])
    ops = Ops(svc, config)
    return create_app(ops, TOKEN).test_client(), ops


@pytest.fixture
def client(tmp_path, nav):
    c, ops = make_app(tmp_path, navidrome_url=nav[1].url, navidrome_user="me", navidrome_pass="s3cret-pw")
    return c


# ── wiring ──────────────────────────────────────────────────────────────────────────────
def test_the_player_uses_navidrome_else_the_library_server_else_is_off():
    assert build_player({}) is None
    assert build_player({"navidrome_url": "http://nd"}) is None                                  # no credentials
    assert build_player({"library_url": "http://lib", "library_api_key": "k"}) is None           # filesystem index
    lib = build_player({"library_index": "opensubsonic", "library_url": "http://lib/", "library_api_key": "k"})
    assert lib.url == "http://lib" and lib.label == "library"
    nd = build_player({"navidrome_url": "http://nd", "navidrome_user": "u", "navidrome_pass": "p",
                       "library_index": "opensubsonic", "library_url": "http://lib", "library_api_key": "k"})
    assert nd.url == "http://nd" and nd.label == "navidrome"


def test_status_says_whether_the_player_is_on(tmp_path, client):
    assert client.get("/api/status", headers=H).json["player"] == {"enabled": True, "server": "navidrome", "can_edit": True, "can_share": True}
    off, _ = make_app(tmp_path / "off")
    assert off.get("/api/status", headers=H).json["player"] == {"enabled": False, "server": None, "can_edit": False, "can_share": False}
    r = off.post("/api/player/stream", json={"path": ROWS[0]["path"]}, headers=H)
    assert r.status_code == 409 and r.json["error"] == "player_off"


# ── song ids ────────────────────────────────────────────────────────────────────────────
def test_a_title_search_finds_the_song_and_the_id_is_remembered(nav):
    fake, srv = nav
    p = SubsonicPlayer(srv.url, user="u", password="p")
    assert p.song_id("Band/LP/02 - Two.mp3", title="Two") == "nd-1"
    assert [r.query["query"] for r in srv.calls("/rest/search3")] == ["Two"]                     # no full walk
    assert p.song_id("Band/LP/02 - Two.mp3", title="Two") == "nd-1" and len(srv.calls("/rest/search3")) == 1


def test_a_search_miss_walks_the_library_but_not_on_every_request(nav):
    fake, srv = nav
    now = [1000.0]
    p = SubsonicPlayer(srv.url, user="u", password="p", clock=lambda: now[0])
    assert p.song_id("Band/LP/01 - One.mp3", title="Wrong title") == "nd-0"                     # found by the walk
    walks = lambda: [r for r in srv.calls("/rest/search3") if r.query["query"] == ""]          # noqa: E731
    assert len(walks()) == 1
    assert p.song_id("Solo/X/01 - Unknown.mp3", title="Unknown") is None                        # not on the server
    assert len(walks()) == 1                                                                     # the walk is recent
    fake.songs.append({"id": "nd-9", "path": "Solo/X/01 - Unknown.mp3", "title": "Renamed", "artist": "Solo"})
    now[0] += INDEX_MIN_GAP + 1
    assert p.song_id("Solo/X/01 - Unknown.mp3", title="Unknown") == "nd-9" and len(walks()) == 2


# ── the stream relay ────────────────────────────────────────────────────────────────────
def test_the_stream_link_is_signed_and_relays_audio_with_ranges(client, nav):
    fake, srv = nav
    r = client.post("/api/player/stream", json={"path": "Band/LP/01 - One.mp3"}, headers=H)
    assert r.status_code == 200 and r.json["url"].startswith("/api/player/stream/0/nd-0?exp=")
    assert "s3cret" not in r.get_data(as_text=True)
    url = r.json["url"]
    full = client.get(url)                                                                       # no bearer: signed
    assert full.status_code == 200 and full.data == AUDIO and full.mimetype == "audio/mpeg"
    part = client.get(url, headers={"Range": "bytes=10-19"})
    assert part.status_code == 206 and part.data == AUDIO[10:20]
    assert part.headers["Content-Range"] == f"bytes 10-19/{len(AUDIO)}" and part.headers["Accept-Ranges"] == "bytes"
    assert srv.calls("/rest/stream")[-1].headers["Range"] == "bytes=10-19"
    assert client.get(url.replace("sig=", "sig=0")).status_code == 404                           # tampered
    assert client.get(url.replace("nd-0", "nd-1")).status_code == 404                            # another song
    assert client.get("/api/player/stream/0/nd-0").status_code == 404                            # unsigned
    assert client.get(url.replace("/0/nd-0", "/1/nd-0")).status_code == 404                     # another account
    assert client.get("/api/player/artist?name=Band").status_code == 401                         # the rest needs a login


def test_unknown_files_and_server_errors_are_reported(tmp_path, client, nav):
    r = client.post("/api/player/stream", json={"path": "Solo/X/01 - Unknown.mp3"}, headers=H)
    assert r.status_code == 404 and r.json["error"] == "not_on_server"
    assert client.post("/api/player/stream", json={"path": "nope.mp3"}, headers=H).status_code == 404
    nav[0].user_ok = False
    bad, _ = make_app(tmp_path / "bad", navidrome_url=nav[1].url, navidrome_user="me", navidrome_pass="wrong")
    r = bad.post("/api/player/stream", json={"path": ROWS[0]["path"]}, headers=H)
    assert r.status_code == 502 and r.json["error"] == "subsonic_error" and "wrong" not in r.get_data(as_text=True)


def test_a_server_error_instead_of_audio_is_a_502(client, nav):
    url = client.post("/api/player/stream", json={"path": ROWS[0]["path"]}, headers=H).json["url"]
    nav[0].songs[0]["id"] = "moved"                                                              # the id went away
    r = client.get(url)
    assert r.status_code == 502 and r.json["error"] == "subsonic_error"


def test_scrobbles_mark_now_playing_and_record_plays(client, nav):
    assert client.post("/api/player/scrobble", json={"path": ROWS[1]["path"]}, headers=H).json == {"ok": True}
    client.post("/api/player/scrobble", json={"path": ROWS[1]["path"], "submission": True}, headers=H)
    assert nav[0].scrobbles == [("nd-1", "false"), ("nd-1", "true")]


# ── the full-screen player: details and lyrics ──────────────────────────────────────────
@pytest.fixture
def no_lrclib(monkeypatch):
    asked = []
    monkeypatch.setattr("music_grabber.lrclib.fetch_lyrics", lambda *a: asked.append(a) or None)
    return asked


def test_track_details_name_every_credited_artist(client, no_lrclib):
    r = client.get("/api/player/track", query_string={"path": ROWS[3]["path"]}, headers=H)
    assert r.status_code == 200
    j = r.json
    assert (j["title"], j["album"], j["album_artist"], j["year"]) == ("Guest", "Comp", "Other", 2030)
    assert j["artists"] == ["Other", "Band"] and j["lyrics"] is None
    assert client.get("/api/player/track?path=nope.mp3", headers=H).status_code == 404


def test_synced_lyrics_come_from_the_server_with_its_offset_and_are_remembered(client, nav, no_lrclib):
    nav[0].lyrics = {"nd-0": [
        {"lang": "eng", "synced": False, "line": [{"value": "plain one"}]},
        {"lang": "eng", "synced": True, "offset": 500, "line": [{"start": 1000, "value": "first"}, {"start": 4200, "value": "second"}]},
    ]}
    for _ in range(2):
        j = client.get("/api/player/track", query_string={"path": ROWS[0]["path"]}, headers=H).json
        assert j["lyrics"] == {"synced": True, "source": "server", "lines": [{"t": 0.5, "text": "first"}, {"t": 3.7, "text": "second"}]}
    assert nav[0].lyric_calls == 1 and no_lrclib == []


def test_lrclib_fills_in_when_the_server_has_no_lyrics(client, nav, monkeypatch):
    nav[0].lyrics = None                                                     # a plain Subsonic server
    monkeypatch.setattr("music_grabber.lrclib.fetch_lyrics", lambda *a: {
        "plain": "a\nb", "synced": "[ti:Two]\n[00:01.50]a\n[00:03.00][00:09.00]b\n", "instrumental": False})
    j = client.get("/api/player/track", query_string={"path": ROWS[1]["path"]}, headers=H).json
    assert j["lyrics"] == {"synced": True, "source": "lrclib",
                           "lines": [{"t": 1.5, "text": "a"}, {"t": 3.0, "text": "b"}, {"t": 9.0, "text": "b"}]}
    monkeypatch.setattr("music_grabber.lrclib.fetch_lyrics", lambda *a: {"plain": "x\ny", "synced": "", "instrumental": False})
    j = client.get("/api/player/track", query_string={"path": ROWS[2]["path"]}, headers=H).json
    assert j["lyrics"] == {"synced": False, "source": "lrclib", "lines": [{"t": None, "text": "x"}, {"t": None, "text": "y"}]}


def test_lrc_parsing_handles_offsets_tags_and_repeats():
    from music_grabber.lrclib import parse_lrc
    assert parse_lrc("[ar:X]\n[offset:+1000]\n[00:02.00]hi\n[01:00.5][00:01]\nno time") == [
        {"t": 0.0, "text": ""}, {"t": 1.0, "text": "hi"}, {"t": 59.5, "text": ""}]


# ── what to play ────────────────────────────────────────────────────────────────────────
def test_play_artist_lists_own_albums_newest_first_then_appearances_with_covers(client):
    r = client.get("/api/player/artist?name=band", headers=H)
    assert [t["title"] for t in r.json["tracks"]] == ["Fresh", "One", "Two", "Guest"]
    t = r.json["tracks"][0]
    assert t["album"] == "New" and t["artist"] == "Band" and t["cover_url"].startswith("/api/library/cover/")
    assert client.get("/api/player/artist?name=nobody", headers=H).status_code == 404


def test_shuffle_all_returns_random_library_tracks(client):
    r = client.get("/api/player/random?n=3", headers=H)
    assert r.status_code == 200 and len(r.json["tracks"]) == 3
    assert {t["path"] for t in r.json["tracks"]} <= {row["path"] for row in ROWS}
    assert len(client.get("/api/player/random?n=9999", headers=H).json["tracks"]) == len(ROWS)
    assert client.get("/api/player/random?n=x", headers=H).status_code == 400


# ── each account's own Navidrome login ─────────────────────────────────────────────────
def _sign_in(client, name):
    r = client.post("/api/auth/login", json={"username": name, "password": "correct-horse-battery"})
    assert r.status_code == 200, r.json
    return {"Authorization": f"Bearer {r.json['token']}"}


@pytest.fixture
def household(tmp_path):
    """The installation plays as "house"; ana and rui are accounts here with their own Navidrome users."""
    fake = FakeNav(PATHS, accounts={"house": "house-pw", "ana": "ana-pw", "rui": "rui-pw"})
    with FakeServer(fake.handler) as srv:
        client, ops = make_app(tmp_path, navidrome_url=srv.url, navidrome_user="house", navidrome_pass="house-pw")
        r = client.post("/api/auth/setup", json={"username": "ana", "password": "correct-horse-battery", "api_token": TOKEN})
        assert r.status_code == 201, r.json
        ana = {"Authorization": f"Bearer {r.json['token']}"}
        assert client.post("/api/users", json={"username": "rui", "password": "correct-horse-battery"}, headers=ana).status_code == 201
        yield fake, srv, client, ops, ana, _sign_in(client, "rui")


def test_an_account_saves_its_own_navidrome_login_and_never_sees_the_password(household):
    fake, srv, client, ops, ana, rui = household
    r = client.get("/api/me/navidrome", headers=ana)
    assert r.json == {"url": "", "username": "", "password_set": False, "default_url": srv.url, "updated_at": None}
    bad = client.put("/api/me/navidrome", json={"username": "ana", "password": "nope"}, headers=ana)
    assert bad.status_code == 400 and bad.json["error"] == "bad_login" and ops.db.get_user_subsonic(1) is None
    assert client.put("/api/me/navidrome", json={"url": "ftp://x", "username": "ana", "password": "ana-pw"},
                      headers=ana).json["error"] == "invalid_login"
    assert client.put("/api/me/navidrome", json={"username": "ana"}, headers=ana).json["error"] == "invalid_login"
    r = client.put("/api/me/navidrome", json={"username": " ana ", "password": "ana-pw"}, headers=ana)
    assert r.status_code == 200 and r.json["username"] == "ana" and r.json["password_set"] is True
    assert "ana-pw" not in r.get_data(as_text=True) and "ana-pw" not in client.get("/api/me/navidrome", headers=ana).get_data(as_text=True)
    # an empty password keeps the saved one (the form never shows it)
    r = client.put("/api/me/navidrome", json={"url": srv.url + "/", "username": "ana", "password": ""}, headers=ana)
    assert r.status_code == 200 and r.json["url"] == srv.url and ops.db.get_user_subsonic(1)["password"] == "ana-pw"
    assert client.get("/api/me/navidrome", headers=rui).json["password_set"] is False         # rui's is separate
    assert client.get("/api/me/navidrome", headers=H).json["error"] == "no_account"            # the API token has none
    assert client.delete("/api/me/navidrome", headers=ana).json["password_set"] is False


def test_an_account_tests_a_navidrome_login_without_saving_it(household):
    fake, srv, client, ops, ana, rui = household
    bad = client.post("/api/me/navidrome/test", json={"username": "ana", "password": "nope"}, headers=ana)
    assert bad.status_code == 400 and bad.json["error"] == "bad_login"
    r = client.post("/api/me/navidrome/test", json={"username": "ana", "password": "ana-pw"}, headers=ana)
    assert r.status_code == 200 and r.json["ok"] is True and r.json["server"] == srv.url
    assert "ana-pw" not in r.get_data(as_text=True) and ops.db.get_user_subsonic(1) is None    # nothing saved
    assert client.post("/api/me/navidrome/test", json={"username": "ana"}, headers=ana).json["error"] == "invalid_login"
    client.put("/api/me/navidrome", json={"username": "ana", "password": "ana-pw"}, headers=ana)
    # an empty password tests the saved one
    assert client.post("/api/me/navidrome/test", json={"username": "ana", "password": ""}, headers=ana).json["ok"] is True
    unreachable = client.post("/api/me/navidrome/test", json={"url": "http://127.0.0.1:9", "username": "ana", "password": "x"}, headers=ana)
    assert unreachable.status_code == 502 and unreachable.json["error"] == "subsonic_unreachable"
    assert client.post("/api/me/navidrome/test", json={}, headers=H).json["error"] == "no_account"


def test_the_player_streams_and_scrobbles_as_the_signed_in_account(household):
    fake, srv, client, ops, ana, rui = household
    client.put("/api/me/navidrome", json={"username": "ana", "password": "ana-pw"}, headers=ana)
    assert client.get("/api/status", headers=ana).json["player"] == {"enabled": True, "server": "account", "can_edit": True, "can_share": True}
    assert client.get("/api/status", headers=rui).json["player"] == {"enabled": True, "server": "navidrome", "can_edit": False, "can_share": True}
    for h in (ana, rui, H):
        client.post("/api/player/scrobble", json={"path": ROWS[1]["path"], "submission": True}, headers=h)
    assert fake.scrobbles == [("ana", "nd-1", "true"), ("house", "nd-1", "true"), ("house", "nd-1", "true")]
    url = client.post("/api/player/stream", json={"path": ROWS[0]["path"]}, headers=ana).json["url"]
    assert url.startswith("/api/player/stream/1/nd-0?") and client.get(url).data == AUDIO
    assert srv.calls("/rest/stream")[-1].query["u"] == "ana"
    # a changed password is picked up; a removed login falls back to the installation's
    fake.accounts["ana"] = "new-pw"
    client.put("/api/me/navidrome", json={"username": "ana", "password": "new-pw"}, headers=ana)
    assert client.get(url).status_code == 200 and srv.calls("/rest/stream")[-1].query["u"] == "ana"
    client.delete("/api/me/navidrome", headers=ana)
    assert client.get(url).status_code == 200 and srv.calls("/rest/stream")[-1].query["u"] == "house"


def test_stars_are_read_per_account_and_weigh_only_that_accounts_suggestions(household):
    from music_grabber.releases import ReleaseTracker
    from music_grabber.suggest import taste
    fake, srv, client, ops, ana, rui = household
    ops.config.update(library_index="opensubsonic", library_url=srv.url, library_user="house", library_pass="house-pw")
    fake.starred = {"house": [{"artist": "Band"}], "ana": [{"artist": "Solo"}] * 3}
    client.put("/api/me/navidrome", json={"username": "ana", "password": "ana-pw"}, headers=ana)
    ReleaseTracker(ops.config, ops.db)._read_stars()
    assert taste(ops.db, 1) == {"solo": 3}                       # ana: her own stars
    assert taste(ops.db, 2) == {"band": 1} == taste(ops.db, 0)   # rui has no login: the installation's
    client.delete("/api/me/navidrome", headers=ana)
    assert ops.db.artist_taste(1) == {} and taste(ops.db, 1) == {"band": 1}


# ── loudness, stars and ratings ─────────────────────────────────────────────────────────
def test_the_stream_link_carries_the_servers_replaygain(client, nav):
    fake, _ = nav
    fake.gains["nd-0"] = {"trackGain": -8.5, "albumGain": -7.0, "trackPeak": 0.98}
    r = client.post("/api/player/stream", json={"path": PATHS[0]}, headers=H)
    assert r.json["replay_gain"] == {"track_gain": -8.5, "album_gain": -7.0, "track_peak": 0.98}
    assert client.post("/api/player/stream", json={"path": PATHS[1]}, headers=H).json["replay_gain"] is None


def test_without_the_servers_replaygain_the_files_own_tags_are_read(tmp_path, nav, monkeypatch):
    _, srv = nav
    c, ops = make_app(tmp_path, navidrome_url=srv.url, navidrome_user="me", navidrome_pass="s3cret-pw")
    f = tmp_path / "music" / PATHS[0]
    f.parent.mkdir(parents=True)
    f.write_bytes(b"x")
    monkeypatch.setattr("music_grabber.analysis.read_analysis", lambda p: {"gain_db": -6.0, "peak": 0.9})
    assert c.post("/api/player/stream", json={"path": PATHS[0]}, headers=H).json["replay_gain"] == {"track_gain": -6.0, "track_peak": 0.9}
    assert ops._file_gain("../../etc/passwd") is None                    # never outside the library


def test_star_and_rate_a_track_and_see_it_in_the_details(client, nav, no_lrclib):
    fake, _ = nav
    assert client.get(f"/api/player/track?path={PATHS[0]}", headers=H).json["starred"] is False
    assert client.post("/api/player/star", json={"path": PATHS[0], "starred": True}, headers=H).json == {"ok": True, "starred": True}
    assert client.post("/api/player/rate", json={"path": PATHS[0], "rating": 4}, headers=H).json["rating"] == 4
    d = client.get(f"/api/player/track?path={PATHS[0]}", headers=H).json
    assert d["starred"] is True and d["rating"] == 4 and fake.stars == {"nd-0"}
    client.post("/api/player/star", json={"path": PATHS[0], "starred": False}, headers=H)
    assert fake.stars == set()
    assert client.post("/api/player/rate", json={"path": PATHS[0], "rating": 9}, headers=H).status_code == 400
    assert client.post("/api/player/rate", json={"path": PATHS[0], "rating": "x"}, headers=H).status_code == 400


def test_details_of_a_track_the_server_lacks_have_no_star(client, no_lrclib):
    d = client.get(f"/api/player/track?path={ROWS[4]['path']}", headers=H).json
    assert d["starred"] is None and d["rating"] is None
