"""Browsing the Subsonic server from the player: album shelves, favourites, genres, the server's own playlists,
stars on albums and artists, and its cover art. Against a loopback fake of Navidrome; nothing leaves the machine."""

import pytest
from fake_servers import FakeServer, Reply
from test_mirror import failed, ok
from test_player import H, PATHS, ROWS, FakeNav, make_app

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32


class BrowseNav(FakeNav):
    """FakeNav plus albums, genres, favourites, playlists and covers. Songs are FakeNav's (nd-0..nd-3), plus one the
    library lacks (nd-x) and one under Navidrome's display path rather than the real one (nd-d, the library's Fresh)."""

    def __init__(self):
        super().__init__(PATHS)
        self.extra = {"nd-x": {"id": "nd-x", "path": "Nobody/Else/01 - Gone.mp3", "title": "Gone", "artist": "Nobody"},
                      "nd-d": {"id": "nd-d", "path": "Band/New/01-01 - Fresh.flac", "title": "Fresh", "artist": "Band"}}
        self.albums = {"al-lp": {"id": "al-lp", "name": "LP", "artist": "Band", "year": 2001, "songCount": 2, "coverArt": "al-lp"},
                       "al-gone": {"id": "al-gone", "name": "Else", "artist": "Nobody", "songCount": 1, "coverArt": "al-gone"}}
        self.album_songs = {"al-lp": ["nd-0", "nd-1"], "al-gone": ["nd-x"]}
        self.artists = {"ar-band": {"id": "ar-band", "name": "Band", "albumCount": 2}}
        self.fav = {"song": ["nd-1", "nd-x"], "album": ["al-lp"], "artist": ["ar-band"]}
        self.item_stars: set = set()
        self.lists = {"pl-mine": {"id": "pl-mine", "name": "Mine", "owner": "me", "public": False, "entry": ["nd-0", "nd-x", "nd-2"]},
                      "pl-theirs": {"id": "pl-theirs", "name": "Theirs", "owner": "someone", "public": True, "entry": ["nd-3"]},
                      "pl-mirror": {"id": "pl-mirror", "name": "From Spotify", "owner": "me", "entry": []}}
        self.calls: list = []

    def song(self, sid):
        return self.extra.get(sid) or next(s for s in self.songs if s["id"] == sid)

    def pl(self, p, entries=False):
        out = {k: v for k, v in p.items() if k != "entry"}
        out["songCount"] = len(p["entry"])
        if entries:
            out["entry"] = [self.song(i) for i in p["entry"]]
        return out

    def handler(self, req):
        q, name, qa = req.query, req.path.rsplit("/", 1)[-1], req.query_all
        self.calls.append(name)
        if name == "getAlbumList2":
            if q.get("type") == "byGenre" and not q.get("genre"):
                return Reply(200, failed(10, "genre missing"))
            return ok(albumList2={"album": list(self.albums.values())[:int(q.get("size", 10))]})
        if name == "getAlbum":
            a = self.albums.get(q.get("id"))
            if not a:
                return Reply(200, failed(70, "not found"))
            return ok(album={**a, "song": [self.song(i) for i in self.album_songs[a["id"]]]})
        if name == "getStarred2":
            return ok(starred2={"song": [self.song(i) for i in self.fav["song"]],
                                "album": [self.albums[i] for i in self.fav["album"]],
                                "artist": [self.artists[i] for i in self.fav["artist"]]})
        if name == "getGenres":
            return ok(genres={"genre": [{"value": "Rock", "songCount": 2, "albumCount": 1},
                                        {"value": "Jazz", "songCount": 9, "albumCount": 3}, {"value": ""}]})
        if name == "getSongsByGenre":
            return ok(songsByGenre={"song": [self.song("nd-d"), self.song("nd-x"), self.song("nd-0")]})
        if name == "getPlaylists":
            return ok(playlists={"playlist": [self.pl(p) for p in self.lists.values()]})
        if name == "getPlaylist":
            p = self.lists.get(q.get("id"))
            return ok(playlist=self.pl(p, True)) if p else Reply(200, failed(70, "not found"))
        if name == "createPlaylist":
            pid = f"pl-{len(self.lists)}"
            self.lists[pid] = {"id": pid, "name": q["name"], "owner": "me", "entry": list(qa.get("songId", []))}
            return ok(playlist=self.pl(self.lists[pid], True))
        if name == "updatePlaylist":
            p = self.lists[q["playlistId"]]
            if "name" in q:
                p["name"] = q["name"]
            gone = {int(i) for i in qa.get("songIndexToRemove", [])}
            p["entry"] = [e for i, e in enumerate(p["entry"]) if i not in gone] + list(qa.get("songIdToAdd", []))
            return ok()
        if name == "deletePlaylist":
            self.lists.pop(q["id"])
            return ok()
        if name == "search3" and (int(q.get("albumCount", 20)) or int(q.get("artistCount", 20))) and not int(q.get("songCount", 20)):
            star = lambda x: {**x, **({"starred": "2026-12-01T00:00:00Z"} if x["id"] in self.item_stars else {})}
            return ok(searchResult3={"album": [star(a) for a in self.albums.values() if q["query"].casefold() in a["name"].casefold()],
                                     "artist": [star(a) for a in self.artists.values() if q["query"].casefold() in a["name"].casefold()]})
        if name in ("star", "unstar") and ("albumId" in q or "artistId" in q):
            (self.item_stars.add if name == "star" else self.item_stars.discard)(q.get("albumId") or q.get("artistId"))
            return ok()
        if name == "getCoverArt":
            return Reply(200, raw=PNG, headers={"Content-Type": "image/png"}) if q.get("id") == "al-gone" else Reply(200, failed(70, "no cover"))
        return super().handler(req)


def mirrored(ops):
    """The playlist mirror keeps pl-mirror (for a watched Spotify playlist)."""
    ops.db.save_mirror(ops.db.add_playlist("sp-1", "From Spotify"), remote_id="pl-mirror", state="ok")


@pytest.fixture
def server():
    fake = BrowseNav()
    with FakeServer(fake.handler) as srv:
        yield fake, srv


@pytest.fixture
def app(tmp_path, server):
    c, ops = make_app(tmp_path, navidrome_url=server[1].url, navidrome_user="me", navidrome_pass="s3cret-pw")
    return c, ops


def test_shelves_list_the_servers_albums_with_the_librarys_own_covers_where_it_has_them(app, server):
    c, _ = app
    r = c.get("/api/player/shelf?type=newest&size=10", headers=H)
    assert r.status_code == 200
    lp, gone = r.json["albums"]
    assert (lp["title"], lp["artist"], lp["local"], lp["year"]) == ("LP", "Band", True, 2001)
    assert lp["cover_url"].startswith("/api/library/cover/") and "cover_id" not in lp
    assert gone["local"] is False and gone["cover_url"].startswith("/api/player/cover/")
    pic = c.get(gone["cover_url"])                                  # signed, so an <img> needs no login
    assert pic.status_code == 200 and pic.data == PNG and pic.headers["Content-Type"] == "image/png"
    assert c.get(gone["cover_url"].replace("al-gone", "al-lp")).status_code == 404     # the signature names one cover


def test_shelves_check_the_list_type_and_its_parameters(app):
    c, _ = app
    assert c.get("/api/player/shelf?type=nope", headers=H).json["error"] == "invalid_list"
    assert c.get("/api/player/shelf?type=byGenre", headers=H).status_code == 400
    assert c.get("/api/player/shelf?type=byYear&from=1990", headers=H).status_code == 400
    assert c.get("/api/player/shelf?type=byGenre&genre=Rock", headers=H).status_code == 200


def test_browsing_needs_the_player(tmp_path):
    c, _ = make_app(tmp_path)
    assert c.get("/api/player/shelf?type=newest", headers=H).json["error"] == "player_off"


def test_a_server_album_names_library_tracks_and_remembers_their_ids(app, server):
    c, ops = app
    j = c.get("/api/player/server-album?id=al-lp", headers=H).json
    assert [t["path"] for t in j["tracks"]] == PATHS[:2] and j["missing"] == 0
    assert all(t["cover_url"].startswith("/api/library/cover/") for t in j["tracks"])
    server[0].calls.clear()
    assert c.post("/api/player/stream", json={"path": PATHS[0]}, headers=H).status_code == 200
    assert "search3" not in server[0].calls                         # the id came with the album
    assert c.get("/api/player/server-album?id=al-gone", headers=H).json["missing"] == 1
    assert c.get("/api/player/server-album?id=nope", headers=H).status_code == 404


def test_favourites_list_songs_albums_and_artists(app):
    c, _ = app
    j = c.get("/api/player/starred", headers=H).json
    assert [t["path"] for t in j["tracks"]] == [PATHS[1]] and j["missing"] == 1
    assert [a["title"] for a in j["albums"]] == ["LP"]
    assert j["artists"] == [{"id": "ar-band", "name": "Band", "albums": 2, "local": True}]


def test_genres_sort_by_size_and_their_songs_match_display_paths(app):
    c, _ = app
    assert [g["name"] for g in c.get("/api/player/genres", headers=H).json["genres"]] == ["Jazz", "Rock"]
    j = c.get("/api/player/genre?name=Rock", headers=H).json
    assert [t["path"] for t in j["tracks"]] == [ROWS[2]["path"], PATHS[0]] and j["missing"] == 1
    assert c.get("/api/player/genre?name=", headers=H).status_code == 400


def test_the_servers_playlists_say_whose_they_are_and_which_the_mirror_keeps(app):
    c, ops = app
    mirrored(ops)
    lists = {p["id"]: p for p in c.get("/api/player/playlists", headers=H).json["playlists"]}
    assert (lists["pl-mine"]["mine"], lists["pl-mine"]["managed"], lists["pl-mine"]["songs"]) == (True, False, 3)
    assert lists["pl-theirs"]["mine"] is False and lists["pl-mirror"]["managed"] is True
    j = c.get("/api/player/playlists/pl-mine", headers=H).json
    assert [(t["path"], t["pos"]) for t in j["tracks"]] == [(PATHS[0], 0), (PATHS[2], 2)] and j["missing"] == 1


def test_create_change_and_delete_a_playlist_of_library_tracks(app, server):
    c, _ = app
    r = c.post("/api/player/playlists", json={"name": "Road", "paths": [PATHS[0], ROWS[4]["path"], "nope.mp3"]}, headers=H).json
    assert (r["added"], r["missing"]) == (1, 2)
    pid = r["id"]
    assert server[0].lists[pid]["entry"] == ["nd-0"]
    r = c.patch(f"/api/player/playlists/{pid}", json={"name": "Road trip", "add": [PATHS[1], PATHS[2]], "remove": [0]}, headers=H).json
    assert (r["added"], r["removed"]) == (2, 1)
    assert server[0].lists[pid]["name"] == "Road trip" and server[0].lists[pid]["entry"] == ["nd-1", "nd-2"]
    assert c.patch(f"/api/player/playlists/{pid}", json={"remove": [5]}, headers=H).status_code == 400
    assert c.post("/api/player/playlists", json={"name": " "}, headers=H).json["error"] == "invalid_name"
    assert c.delete(f"/api/player/playlists/{pid}", headers=H).json == {"ok": True} and pid not in server[0].lists


def test_only_the_owner_changes_a_playlist_and_the_mirrors_stay_the_mirrors(app, server):
    c, ops = app
    mirrored(ops)
    assert c.patch("/api/player/playlists/pl-theirs", json={"name": "x"}, headers=H).status_code == 403
    assert c.delete("/api/player/playlists/pl-mirror", headers=H).json["error"] == "playlist_managed"
    assert "pl-mirror" in server[0].lists and server[0].lists["pl-theirs"]["name"] == "Theirs"


def test_star_an_album_and_an_artist(app, server):
    c, _ = app
    q = {"kind": "album", "artist": "Band", "album": "LP"}
    assert c.get("/api/player/item", query_string=q, headers=H).json == {"id": "al-lp", "starred": False}
    assert c.post("/api/player/item/star", json={**q, "starred": True}, headers=H).json == {"ok": True, "starred": True}
    assert c.get("/api/player/item", query_string=q, headers=H).json["starred"] is True
    c.post("/api/player/item/star", json={"kind": "artist", "artist": "band", "starred": True}, headers=H)
    assert server[0].item_stars == {"al-lp", "ar-band"}
    assert c.get("/api/player/item", query_string={"kind": "album", "artist": "Band", "album": "Nope"}, headers=H).status_code == 404
    assert c.get("/api/player/item", query_string={"kind": "song", "artist": "Band"}, headers=H).status_code == 400
