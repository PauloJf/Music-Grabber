"""The web player: song ids, the signed stream relay (Range included), scrobbles and the track lists,
against a loopback fake of Navidrome. Nothing leaves the machine."""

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

    def __init__(self, paths, user_ok=True):
        self.songs = [{"id": f"nd-{i}", "path": p, "title": p.rsplit(" - ", 1)[-1].rsplit(".", 1)[0], "artist": "Band"}
                      for i, p in enumerate(paths)]
        self.user_ok = user_ok
        self.scrobbles: list = []

    def handler(self, req):
        if not self.user_ok:
            return Reply(200, failed(40, "Wrong username or password"))
        q, name = req.query, req.path.rsplit("/", 1)[-1]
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
        if name == "scrobble":
            self.scrobbles.append((q["id"], q["submission"]))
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
    assert client.get("/api/status", headers=H).json["player"] == {"enabled": True, "server": "navidrome"}
    off, _ = make_app(tmp_path / "off")
    assert off.get("/api/status", headers=H).json["player"] == {"enabled": False, "server": None}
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
    assert r.status_code == 200 and r.json["url"].startswith("/api/player/stream/nd-0?exp=")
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
    assert client.get("/api/player/stream/nd-0").status_code == 404                              # unsigned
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
