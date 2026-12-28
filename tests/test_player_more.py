"""The player's second round of Subsonic features: streaming quality (transcodes, and seeking one by offset), the
play queue kept on the server, artist and album info, the server's radio, who is listening now, downloads, shares,
bookmarks for long tracks, the scan status and internet radio. Against a loopback fake of Navidrome."""

import pytest
from fake_servers import FakeServer, Reply
from test_mirror import failed, ok
from test_player import AUDIO, H, PATHS, ROWS, make_app
from test_player_browse import BrowseNav

LONG = {"path": "Mix/Live/01 - Long.mp3", "title": "Long", "artist": "Mix", "album": "Live", "album_artist": "Mix",
        "track_no": 1, "duration_ms": 3_600_000}


class MoreNav(BrowseNav):
    def __init__(self, extensions=("transcodeOffset", "songLyrics")):
        super().__init__()
        self.songs.append({"id": "nd-long", "path": LONG["path"], "title": "Long", "artist": "Mix"})
        self.ext = extensions                         # None: a plain Subsonic server (no such call)
        self.streams: list = []
        self.queue: dict = {}
        self.share_list: list = []
        self.marks: dict = {}
        self.sharing = True

    def handler(self, req):
        q, name, qa = req.query, req.path.rsplit("/", 1)[-1], req.query_all
        if name == "getOpenSubsonicExtensions":
            if self.ext is None:
                return Reply(404, {})
            return ok(openSubsonicExtensions=[{"name": n, "versions": [1]} for n in self.ext])
        if name == "stream":
            self.streams.append({k: q[k] for k in ("id", "maxBitRate", "format", "timeOffset") if k in q})
            if "maxBitRate" in q:                                    # a transcode: no ranges
                return Reply(200, raw=AUDIO[:64], headers={"Content-Type": "audio/mpeg"})
        if name == "getPlayQueue":
            return ok(playQueue=self.queue) if self.queue else Reply(200, failed(70, "no queue"))
        if name == "savePlayQueue":
            self.queue = {"entry": [self.song(i) for i in qa.get("id", [])], "current": q.get("current"),
                          "position": int(q.get("position", 0)), "changed": "2026-12-21T10:00:00Z", "changedBy": "music-grabber"}
            return ok()
        if name == "getArtistInfo2":
            return ok(artistInfo2={"biography": 'Band are a band &amp; more. <a href="https://last.fm/x">Read more on Last.fm</a>',
                                   "lastFmUrl": "https://last.fm/x", "similarArtist": [{"id": "ar-o", "name": "Other"}, {"id": "ar-n", "name": "Nobody"}]})
        if name == "getAlbumInfo2":
            return ok(albumInfo={"notes": "<p>Their <b>first</b> LP.</p>", "musicBrainzId": "mb-1"})
        if name == "getTopSongs":
            return ok(topSongs={"song": [self.song("nd-1"), self.song("nd-x"), self.song("nd-0")]})
        if name == "getSimilarSongs":
            return ok(similarSongs={"song": [self.song(q["id"]), self.song("nd-3"), self.song("nd-x")]})
        if name == "getSimilarSongs2":
            return ok(similarSongs2={"song": [self.song("nd-2")]})
        if name == "getNowPlaying":
            return ok(nowPlaying={"entry": [{**self.song("nd-0"), "username": "ana", "minutesAgo": 1, "playerName": "Symfonium"},
                                            {**self.song("nd-x"), "username": "rui", "minutesAgo": 3, "coverArt": "al-gone"}]})
        if name == "download":
            return Reply(200, raw=b"FLACDATA", headers={"Content-Type": "audio/flac"})
        if name == "getShares":
            return ok(shares={"share": self.share_list})
        if name == "createShare":
            if not self.sharing:
                return Reply(200, failed(0, "Sharing is disabled"))
            ids = qa.get("id", [])
            share = {"id": f"sh-{len(self.share_list)}", "url": f"https://nd/share/{len(self.share_list)}",
                     "description": q.get("description", ""), "expires": q.get("expires"), "visitCount": 0,
                     "entry": [self.song(i) if i.startswith("nd-") else {"title": i, "album": "LP"} for i in ids]}
            self.share_list.append(share)
            return ok(shares={"share": [share]})
        if name == "deleteShare":
            self.share_list = [s for s in self.share_list if s["id"] != q["id"]]
            return ok()
        if name == "getBookmarks":
            return ok(bookmarks={"bookmark": [{"position": pos, "entry": self.song(sid)} for sid, pos in self.marks.items()]})
        if name == "createBookmark":
            self.marks[q["id"]] = int(q["position"])
            return ok()
        if name == "deleteBookmark":
            if q["id"] not in self.marks:
                return Reply(200, failed(70, "no bookmark"))
            self.marks.pop(q["id"])
            return ok()
        if name == "getScanStatus":
            return ok(scanStatus={"scanning": True, "count": 1234, "folderCount": 56, "lastScan": "2026-12-21T09:00:00Z"})
        if name == "getInternetRadioStations":
            return ok(internetRadioStations={"internetRadioStation": [
                {"id": "r1", "name": "Antena 2", "streamUrl": "https://radio/a2.mp3", "homePageUrl": "https://rtp.pt"},
                {"id": "r2", "name": "Broken"}]})
        return super().handler(req)


@pytest.fixture
def server():
    fake = MoreNav()
    with FakeServer(fake.handler) as srv:
        yield fake, srv


@pytest.fixture
def app(tmp_path, server):
    c, ops = make_app(tmp_path, navidrome_url=server[1].url, navidrome_user="me", navidrome_pass="s3cret-pw")
    ops.db.library_upsert([{"source": "filesystem", **LONG}])
    return c, ops


def stream(c, **body):
    return c.post("/api/player/stream", json=body, headers=H)


# ── streaming quality ───────────────────────────────────────────────────────────────────
def test_the_original_file_streams_as_before(app, server):
    c, _ = app
    j = stream(c, path=PATHS[0]).json
    assert (j["bitrate"], j["offset"], j["offset_seek"]) == (0, 0, False)
    assert "b=" not in j["url"]
    assert c.get(j["url"], headers={"Range": "bytes=0-9"}).status_code == 206
    assert server[0].streams[-1] == {"id": "nd-0"}


def test_a_transcode_is_signed_with_its_bitrate_and_starts_at_the_offset(app, server):
    c, _ = app
    j = stream(c, path=PATHS[0], bitrate=128, offset=42.7).json
    assert (j["bitrate"], j["offset"], j["offset_seek"]) == (128, 42, True)
    r = c.get(j["url"])
    assert r.status_code == 200 and r.data == AUDIO[:64]
    assert server[0].streams[-1] == {"id": "nd-0", "maxBitRate": "128", "format": "mp3", "timeOffset": "42"}
    assert c.get(j["url"].replace("b=128", "b=320")).status_code == 404            # the settings are signed
    assert stream(c, path=PATHS[0], bitrate=111).json["error"] == "invalid_stream"


def test_without_transcode_offsets_a_transcode_starts_at_the_top(tmp_path):
    fake = MoreNav(extensions=None)
    with FakeServer(fake.handler) as srv:
        c, _ = make_app(tmp_path, navidrome_url=srv.url, navidrome_user="me", navidrome_pass="pw")
        j = stream(c, path=PATHS[0], bitrate=192, offset=30).json
        assert (j["offset"], j["offset_seek"]) == (0, False)
        c.get(j["url"])
        assert "timeOffset" not in fake.streams[-1]


# ── the play queue on the server ────────────────────────────────────────────────────────
def test_the_queue_is_saved_on_the_server_and_read_back_as_library_tracks(app, server):
    c, _ = app
    assert c.get("/api/player/queue", headers=H).json["tracks"] == []                    # none saved yet
    paths = [PATHS[2], ROWS[4]["path"], PATHS[0], "gone.mp3"]                          # Solo's isn't on the server
    r = c.put("/api/player/queue", json={"paths": paths, "index": 2, "position_ms": 61_000}, headers=H).json
    assert (r["saved"], r["missing"]) == (2, 2)
    assert [e["id"] for e in server[0].queue["entry"]] == ["nd-2", "nd-0"] and server[0].queue["current"] == "nd-0"
    j = c.get("/api/player/queue", headers=H).json
    assert [t["path"] for t in j["tracks"]] == [PATHS[2], PATHS[0]]
    assert (j["index"], j["position_ms"], j["changed_by"]) == (1, 61_000, "music-grabber")
    assert j["tracks"][0]["cover_url"].startswith("/api/library/cover/")
    assert c.put("/api/player/queue", json={"paths": "x"}, headers=H).status_code == 400


# ── artist and album info, the server's radio ──────────────────────────────────────────
def test_artist_info_has_a_plain_bio_similar_artists_and_top_songs_you_own(app):
    c, _ = app
    j = c.get("/api/player/artist-info?name=Band", headers=H).json
    assert j["bio"] == "Band are a band & more."
    assert j["similar"] == [{"id": "ar-o", "name": "Other", "local": True}, {"id": "ar-n", "name": "Nobody", "local": False}]
    assert [t["path"] for t in j["top"]] == [PATHS[1], PATHS[0]] and j["top_missing"] == 1
    assert c.get("/api/player/artist-info?name=Nope", headers=H).status_code == 404


def test_album_info_has_plain_notes(app):
    c, _ = app
    j = c.get("/api/player/album-info?artist=Band&album=LP", headers=H).json
    assert (j["notes"], j["musicbrainz_id"]) == ("Their first LP.", "mb-1")


def test_the_servers_radio_from_a_track_or_an_artist(app):
    c, _ = app
    j = c.get("/api/player/radio", query_string={"path": PATHS[0]}, headers=H).json
    assert [t["path"] for t in j["tracks"]] == [PATHS[3]] and j["missing"] == 1           # not the seed itself
    assert [t["path"] for t in c.get("/api/player/radio?artist=Band", headers=H).json["tracks"]] == [PATHS[2]]
    assert c.get("/api/player/radio", headers=H).status_code == 400


# ── others listening, downloads, shares, bookmarks, the server, stations ────────────────
def test_now_playing_shows_everyone_with_the_librarys_track_where_it_has_one(app):
    c, _ = app
    ana, rui = c.get("/api/player/now-playing", headers=H).json["playing"]
    assert (ana["user"], ana["player"], ana["path"], ana["title"]) == ("ana", "Symfonium", PATHS[0], "One")
    assert ana["cover_url"].startswith("/api/library/cover/")
    assert rui["path"] is None and rui["cover_url"].startswith("/api/player/cover/")


def test_a_download_link_is_signed_and_saves_the_original_file(app):
    c, _ = app
    url = c.post("/api/player/download", json={"path": PATHS[0]}, headers=H).json["url"]
    r = c.get(url)
    assert r.status_code == 200 and r.data == b"FLACDATA"
    assert r.headers["Content-Disposition"] == "attachment; filename*=UTF-8''01%20-%20One.mp3"
    assert c.get(url.replace("sig=", "sig=x")).status_code == 404


def test_shares_for_a_track_an_album_and_a_playlist(app, server):
    c, _ = app
    t = c.post("/api/player/shares", json={"kind": "track", "path": PATHS[1], "description": "listen", "days": 7}, headers=H).json["share"]
    assert (t["url"], t["description"], t["title"]) == ("https://nd/share/0", "listen", "Two")
    assert server[0].share_list[0]["expires"]
    c.post("/api/player/shares", json={"kind": "album", "artist": "Band", "album": "LP"}, headers=H)
    c.post("/api/player/shares", json={"kind": "playlist", "playlist_id": "pl-mine"}, headers=H)
    assert len(c.get("/api/player/shares", headers=H).json["shares"]) == 3
    assert c.delete("/api/player/shares/sh-0", headers=H).json == {"ok": True}
    assert [s["id"] for s in server[0].share_list] == ["sh-1", "sh-2"]
    assert c.post("/api/player/shares", json={"kind": "track", "path": PATHS[1], "days": 999}, headers=H).status_code == 400
    server[0].sharing = False
    r = c.post("/api/player/shares", json={"kind": "track", "path": PATHS[1]}, headers=H)
    assert r.status_code == 502 and "Sharing is disabled" in r.json["message"]


@pytest.mark.parametrize("reply", [Reply(200, failed(0, 'Browsy doesn\'t have "createShare"')), Reply(501),
                                   Reply(200, failed(0, "Method 'createShare' is not supported by this server."))])
def test_a_server_without_shared_links_is_asked_once(tmp_path, reply):
    fake = MoreNav()
    with FakeServer(lambda req: reply if "createShare" in req.path else fake.handler(req)) as srv:
        c, _ = make_app(tmp_path, navidrome_url=srv.url, navidrome_user="me", navidrome_pass="pw")
        can = lambda: c.get("/api/status", headers=H).json["player"]["can_share"]  # noqa: E731
        assert can() is True
        r = c.post("/api/player/shares", json={"kind": "track", "path": PATHS[1]}, headers=H)
        assert (r.status_code, r.json["error"], can()) == (409, "no_sharing", False)


def test_a_long_track_remembers_where_it_stopped(app, server):
    c, _ = app
    assert stream(c, path=LONG["path"]).json["bookmark_ms"] is None
    assert c.post("/api/player/bookmark", json={"path": LONG["path"], "position_ms": 754_000}, headers=H).json["position_ms"] == 754_000
    assert stream(c, path=LONG["path"]).json["bookmark_ms"] == 754_000
    assert stream(c, path=PATHS[0]).json["bookmark_ms"] is None                          # short tracks don't look
    c.post("/api/player/bookmark", json={"path": LONG["path"], "position_ms": 0}, headers=H)
    assert server[0].marks == {}
    assert c.post("/api/player/bookmark", json={"path": LONG["path"], "position_ms": 0}, headers=H).status_code == 200


def test_the_server_says_what_it_supports_and_how_its_scan_goes(app):
    c, _ = app
    j = c.get("/api/player/server", headers=H).json
    assert j["extensions"] == ["songLyrics", "transcodeOffset"]
    assert j["scan"] == {"scanning": True, "count": 1234, "folders": 56, "last_scan": "2026-12-21T09:00:00Z"}


def test_internet_radio_lists_stations_that_have_a_stream(app):
    c, _ = app
    assert c.get("/api/player/stations", headers=H).json["stations"] == [
        {"id": "r1", "name": "Antena 2", "stream_url": "https://radio/a2.mp3", "homepage": "https://rtp.pt"}]
