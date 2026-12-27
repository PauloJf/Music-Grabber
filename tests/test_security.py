"""What the security review of December 2026 found (docs/security.md, 17 to 30)."""

import logging
import time

import pytest
import requests
from fake_servers import FakeServer, Reply
from test_player import H, PATHS, TOKEN, FakeNav, _sign_in, household, make_app  # noqa: F401  (household: a fixture)
from test_player_relay import evil, link  # noqa: F401  (evil: a fixture)

from music_grabber import notify, spotify, subsonic, tagger_link, tagging, text
from music_grabber.api import AuthThrottle, Places, create_app
from music_grabber.ops import OpsError
from music_grabber.urls import real_url, server_key

PW = "correct-horse-battery"
AUDIO = {"Content-Type": "audio/mpeg"}


# ── where an address really leads ──────────────────────────────────────────────────────
def test_an_address_is_read_as_requests_reads_it():
    assert (server_key("http://10.0.0.1\\@example.org/") or ("",))[0] != "example.org"
    assert server_key("HTTP://Nav:80/music/") == server_key("http://nav/music") == ("nav", 80, "/music")
    for bad in ("", "nav:4533", "ftp://nav/", "http://", "http://user:pw@nav/", "file:///etc/passwd"):
        assert server_key(bad) is None
    with pytest.raises(requests.RequestException):
        real_url("http://")


def test_a_backslash_cannot_smuggle_a_redirect_to_another_machine(evil):  # noqa: F811
    client, _, answers, srv = evil
    with FakeServer(lambda req: Reply(200, raw=b"INTERNAL", headers=AUDIO)) as inner:
        port = inner.url.rsplit(":", 1)[1]
        # urlsplit reads the host after the "@" (the allowed one); requests connects to the one before the backslash
        answers["stream"] = Reply(302, headers={"Location": f"http://localhost:{port}\\@{srv.url[7:]}/meta"})
        r = client.get(link(client))
        assert r.status_code == 502 and b"INTERNAL" not in r.data and not inner.requests


def test_a_cover_address_is_checked_as_it_will_be_asked(monkeypatch):
    checked, asked, body = [], [], [b"<html>router admin</html>"]

    class Resp:
        status_code, is_redirect, is_permanent_redirect, headers = 200, False, False, {"Content-Type": "image/jpeg"}
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def close(self): pass
        def raise_for_status(self): pass
        def iter_content(self, n): yield body[0]
    monkeypatch.setattr(tagging, "_public_http_url", lambda url: checked.append(url) or True)
    monkeypatch.setattr(tagging.requests, "get", lambda url, **k: asked.append(url) or Resp())
    monkeypatch.setattr(tagging, "resize_cover", lambda data: data)
    assert tagging.fetch_cover("http://10.0.0.1\\@example.org/a.jpg") is None                   # not a picture
    assert checked == asked and "\\" not in asked[0]
    body[0] = b"\xff\xd8\xff" + b"x" * 50
    assert tagging.fetch_cover("https://example.org/a.jpg") == body[0]
    monkeypatch.setattr(tagging, "MAX_COVER_SECONDS", -1)                                        # dripping in for ever
    assert tagging.fetch_cover("https://example.org/a.jpg") is None


@pytest.mark.parametrize("url", ["http://nav\\@other/", "http://nav/x?y=", "http://nav/#", "http://u:p@nav/", "http://na v/"])
def test_a_login_address_cannot_steer_the_request(household, url):  # noqa: F811
    _, srv, client, _, ana, _ = household
    before = len(srv.requests)
    r = client.post("/api/me/navidrome/test", json={"url": url, "username": "ana", "password": "ana-pw"}, headers=ana)
    assert r.status_code == 400 and r.json["error"] == "invalid_login" and len(srv.requests) == before


# ── text made to keep a pattern busy ───────────────────────────────────────────────────
@pytest.mark.parametrize("fn", [text.normalize_title, text.normalize_artist, text.extract_feat, text.split_artist_credits,
                                text.split_genres, text.title_key])
def test_hostile_names_take_no_time(fn):
    start = time.monotonic()
    for bad in ("(" * 60_000, "feat " * 12_000, "a (" * 20_000, " " * 60_000 + "x", "a & " * 15_000):
        fn(bad)
    assert time.monotonic() - start < 2


def test_what_enters_the_queue_is_cut(household):  # noqa: F811
    db = household[3].db
    item = db.get_grab_item(db.enqueue_grab({"title": "x" * 9000, "artist": "y" * 9000, "cover_url": "https://c/" + "z" * 900}))
    assert len(item["title"]) == len(item["artist"]) == 500 and len(item["cover_url"]) == 910


# ── one account must not be able to stop the rest ──────────────────────────────────────
def test_an_endless_or_odd_answer_is_dropped(evil, monkeypatch):  # noqa: F811
    _, _, answers, srv = evil
    ping = lambda: subsonic.call(srv.url, "ping", user="u", password="p")  # noqa: E731
    for raw in (b"[1]", b'{"subsonic-response": [1]}', b"[" * 200_000):
        answers["ping"] = Reply(200, raw=raw)
        with pytest.raises(subsonic.SubsonicError, match="not a Subsonic"):
            ping()
    monkeypatch.setattr(subsonic, "MAX_ANSWER_BYTES", 1000)
    with pytest.raises(subsonic.SubsonicError, match="too long"):
        ping()
    answers["ping"] = Reply(200, raw=b" ")
    monkeypatch.setattr(subsonic, "MAX_ANSWER_SECONDS", -1)
    with pytest.raises(subsonic.SubsonicError, match="too long"):
        ping()


def test_a_second_sync_is_refused_instead_of_waiting(household):  # noqa: F811
    _, _, client, ops, ana, _ = household
    pid = ops.db.add_playlist("PL1", "Mix")
    with ops.svc.sync._lock:
        for data in ({}, {"playlist_id": pid}):
            r = client.post("/api/sync", json=data, headers=ana)
            assert r.status_code == 409 and r.json["error"] == "already_syncing"


def test_places_are_counted_per_account_and_given_back():
    p = Places(2)
    assert p.take(1) and p.take(1) and not p.take(1) and p.take(2)
    p.leave(1)
    assert p.take(1)
    for who in (1, 1, 2): p.leave(who)
    assert p._n == {}


def test_one_account_cannot_hold_every_thread(household, monkeypatch):  # noqa: F811
    _, _, client, ops, ana, rui = household
    app, seen = client.application, []

    def slow(*a):                                       # its server is slow: more of its requests come in meanwhile
        if len(seen) < 30:
            seen.append(None)
            n = len(seen) - 1
            seen[n] = app.test_client().get("/api/player/queue", headers=rui).status_code
            assert app.test_client().get("/api/me", headers=ana).status_code == 200
        return {"tracks": []}
    monkeypatch.setattr(ops, "player_queue", slow)
    assert client.get("/api/player/queue", headers=rui).status_code == 200
    assert len(seen) == 12 and seen[-1] == 429
    assert client.get("/api/me", headers=rui).status_code == 200                                  # every place given back


def test_one_account_cannot_hold_every_stream(evil):  # noqa: F811
    client, ops, answers, _ = evil
    answers["stream"] = Reply(200, raw=b"x" * 300_000, headers=AUDIO)
    ops.create_first_admin("admin", PW)
    url = client.post("/api/player/stream", json={"path": PATHS[0]}, headers=_sign_in(client, "admin")).json["url"]
    held = [client.get(url, buffered=False) for _ in range(4)]
    assert client.get(url).status_code == 503 and client.get(link(client)).status_code == 200
    for r in held: r.close()
    answers["stream"] = Reply(500)
    assert [client.get(url).status_code for _ in range(6)] == [502] * 6                           # a failure keeps no place


# ── an account without its own Navidrome login only listens ────────────────────────────
def test_the_installations_things_on_the_server_are_not_everyones(household):  # noqa: F811
    _, srv, client, ops, ana, rui = household
    uid = next(u["id"] for u in ops.users_list()["users"] if u["username"] == "rui")
    before = len(srv.requests)
    for write in (lambda: ops.player_star(PATHS[1], True, uid), lambda: ops.player_rate(PATHS[1], 3, uid),
                  lambda: ops.player_item_star("album", "Band", "LP", True, uid), lambda: ops.player_queue_save([PATHS[1]], 0, 0, uid),
                  lambda: ops.player_playlist_create("Mine", [PATHS[1]], user_id=uid),
                  lambda: ops.player_playlist_update("p1", "Taken over", user_id=uid),
                  lambda: ops.player_playlist_delete("p1", uid),
                  lambda: ops.player_share_create("track", PATHS[1], user_id=uid), lambda: ops.player_share_delete("s1", uid),
                  lambda: ops.player_bookmark(PATHS[1], 5000, uid)):
        with pytest.raises(OpsError) as e:
            write()
        assert (e.value.code, e.value.http) == ("own_login_needed", 403)
    assert ops.player_queue(uid)["tracks"] == []                                  # nor does it start from another's queue
    assert len(srv.requests) == before
    star = lambda h: client.post("/api/player/star", json={"path": PATHS[1], "starred": True}, headers=h).status_code  # noqa: E731
    can = lambda h: client.get("/api/status", headers=h).json["player"]["can_edit"]  # noqa: E731
    assert star(rui) == 403 and can(rui) is False
    assert client.post("/api/player/scrobble", json={"path": PATHS[1], "submission": True}, headers=rui).status_code == 200
    assert client.post("/api/player/stream", json={"path": PATHS[1]}, headers=rui).status_code == 200
    assert (star(ana), can(ana), star(H), can(H)) == (200, True, 200, True)       # an administrator, the API token
    client.put("/api/me/navidrome", json={"username": "rui", "password": "rui-pw"}, headers=rui)
    assert (star(rui), can(rui)) == (200, True)


def test_playlists_and_shares_say_whose_they_are(household, monkeypatch):  # noqa: F811
    from music_grabber.player import SubsonicPlayer
    _, _, client, _, ana, rui = household
    monkeypatch.setattr(SubsonicPlayer, "playlists", lambda self: [{"id": "p1", "name": "House", "owner": "house", "songCount": 1}])
    monkeypatch.setattr(SubsonicPlayer, "shares", lambda self: [{"id": "s1", "url": "http://x/s1", "username": "house"},
                                                               {"id": "s2", "url": "http://x/s2", "username": "ana"}])
    mine = lambda what, h: [x["mine"] for x in client.get(f"/api/player/{what}", headers=h).json[what]]  # noqa: E731
    assert mine("playlists", ana) == [True] and mine("playlists", rui) == [False]
    assert mine("shares", ana) == [True, False] and mine("shares", rui) == [False, False]


def test_lyrics_from_an_accounts_own_server_stay_with_it(household):  # noqa: F811
    fake, _, client, _, ana, rui = household
    fake.lyrics = {"nd-1": [{"synced": False, "line": [{"value": "made up by that server"}]}]}
    client.put("/api/me/navidrome", json={"username": "rui", "password": "rui-pw"}, headers=rui)
    lyrics = lambda h: client.get("/api/player/track", query_string={"path": PATHS[1]}, headers=h).text  # noqa: E731
    assert "made up" in lyrics(rui)
    fake.lyrics = {}
    assert "made up" in lyrics(rui) and "made up" not in lyrics(ana)


# ── tokens, passwords and the lockout ──────────────────────────────────────────────────
def test_a_neighbours_wrong_tokens_do_not_lock_out_who_is_signed_in(household):  # noqa: F811
    _, _, client, _, ana, _ = household
    wrong = {"Authorization": "Bearer wrong"}
    assert [client.get("/api/me", headers=wrong).status_code for _ in range(11)] == [401] * 10 + [429]
    assert client.get("/api/me", headers=H).status_code == 429                                   # the one that can be guessed
    assert client.post("/api/auth/login", json={"username": "ana", "password": PW}).status_code == 429
    assert client.get("/api/me", headers=ana).status_code == 200


def test_guessing_a_password_from_an_open_session_is_slowed_down(household):  # noqa: F811
    _, srv, client, _, ana, rui = household
    change = lambda h, cur: client.post("/api/me/password", json={"current": cur, "new": "another-long-password"}, headers=h)  # noqa: E731
    assert {change(rui, "guess").json["error"] for _ in range(10)} == {"bad_credentials"}
    assert change(rui, PW).status_code == 429 and change(ana, "guess").json["error"] == "bad_credentials"      # that account only
    test = lambda pw: client.post("/api/me/navidrome/test", json={"username": "house", "password": pw}, headers=rui)  # noqa: E731
    assert {test("guess").json["error"] for _ in range(10)} == {"bad_login"}
    before = len(srv.requests)
    assert test("house-pw").status_code == 429 and len(srv.requests) == before
    assert client.put("/api/me/navidrome", json={"username": "house", "password": "house-pw"}, headers=rui).status_code == 429


@pytest.mark.parametrize("name, pw", [(5, PW), ("ana", 5), ("ana", None), ("ana", ["x"]), ({}, {})])
def test_odd_input_at_sign_in_is_a_wrong_password(household, name, pw):  # noqa: F811
    c = create_app(household[3], TOKEN, throttle=AuthThrottle(max_failures=1)).test_client()
    assert c.post("/api/auth/login", json={"username": name, "password": pw}).status_code == 401
    assert c.post("/api/auth/login", json={"username": "ana", "password": PW}).status_code == 429        # and it counted


def test_half_a_character_is_refused_everywhere(household):  # noqa: F811
    _, _, client, _, ana, _ = household
    for url, data in (("/api/auth/login", {"username": "ana", "password": "\ud800" * 12}), ("/api/queue", {"title": "\ud800"})):
        assert client.post(url, json=data, headers=ana).status_code == 400


def test_odd_input_at_setup_is_refused(tmp_path):
    client, _ = make_app(tmp_path)
    setup = lambda **kw: client.post("/api/auth/setup", json={"username": "ana", "password": PW, "api_token": TOKEN, **kw}).status_code  # noqa: E731
    assert [setup(username=5), setup(password=5), setup(password="\ud800" * 12), setup(api_token="é" * 20), setup(api_token=5)] == [400, 400, 400, 401, 401]
    assert setup() == 201


def test_a_saved_password_goes_only_to_the_server_it_was_saved_for(household):  # noqa: F811
    _, _, client, _, ana, _ = household
    client.put("/api/me/navidrome", json={"username": "ana", "password": "ana-pw"}, headers=ana)
    assert client.post("/api/me/navidrome/test", json={"username": "ana", "password": ""}, headers=ana).status_code == 200
    with FakeServer(FakeNav(PATHS).handler) as other:
        for call, url in ((client.post, "/api/me/navidrome/test"), (client.put, "/api/me/navidrome")):
            r = call(url, json={"url": other.url, "username": "ana", "password": ""}, headers=ana)
            assert r.status_code == 400 and "password" in r.json["message"] and not other.requests


def test_the_saved_bpm_tagger_key_goes_only_to_its_own_address(household):  # noqa: F811
    ops = household[3]
    ops.config.update(bpm_tagger_url="http://tagger.lan:5000", bpm_tagger_api_key="secret-key")
    with FakeServer(lambda req: Reply(200, {"accounts": []})) as other:
        with pytest.raises(OpsError) as e:
            ops.test_tagger(other.url)
        assert e.value.code == "key_needed" and not other.requests
        ops.test_tagger(other.url, "typed-key")
        assert other.requests and "secret-key" not in str([r.headers for r in other.requests])


def test_an_address_that_only_looks_like_the_saved_one_is_another():
    assert tagger_link.same_server("http://Tagger.lan:5000/", "http://tagger.lan:5000")
    assert not tagger_link.same_server("http://10.0.0.1\\@tagger.lan:5000", "http://tagger.lan:5000")
    assert not tagger_link.same_server("http://x@tagger.lan:5000", "http://tagger.lan:5000")


def test_a_password_reset_ends_the_links_too(household):  # noqa: F811
    _, _, client, ops, ana, rui = household
    new = lambda what, h: client.post(f"/api/player/{what}", json={"path": PATHS[0]}, headers=h).json["url"]  # noqa: E731
    hers, his, file = new("stream", ana), new("stream", rui), new("download", rui)
    assert client.get(hers).status_code == client.get(his).status_code == 200 and client.get(file).status_code != 404
    uid = next(u["id"] for u in ops.users_list()["users"] if u["username"] == "rui")
    assert client.patch(f"/api/users/{uid}", json={"password": "another-long-password"}, headers=ana).status_code == 200
    assert client.get(his).status_code == client.get(file).status_code == 404
    assert client.get(hers).status_code == 200                                                    # nobody else's


# ── what is logged, and what goes into an address ──────────────────────────────────────
def test_the_ntfy_topic_is_not_logged(caplog):
    with caplog.at_level(logging.DEBUG, logger="music_grabber"), FakeServer(lambda req: Reply(403)) as srv:
        for url in ("http://127.0.0.1:9", srv.url):
            notify.Notifier.from_config({"ntfy_url": url, "ntfy_topic": "my-secret-topic"}).send_grabber("t", "b")
    said = [r.getMessage() for r in caplog.records if r.name.startswith("music_grabber")]
    assert any("HTTP 403" in m for m in said) and "my-secret-topic" not in "".join(said)


def test_a_playlist_id_is_letters_and_digits(monkeypatch):
    assert spotify.parse_playlist_id("spotify:playlist:37i9dQZF1DX") == "37i9dQZF1DX"
    for bad in ("../me", "abc/../x", "spotify:playlist:a/b", "a b", "é", "a%2Fb"):
        assert spotify.parse_playlist_id(bad) == "", bad
    client = spotify.SpotifyClient({}, None)
    monkeypatch.setattr(client, "_get", lambda *a, **k: pytest.fail("asked"))
    assert client.get_track_isrc("../me") == ""
