"""The relay to an account's own music server: that server is not trusted. It answers with whatever it likes, and we serve
it from our own address."""

import pytest
from fake_servers import FakeServer, Reply
from test_player import H, PATHS, FakeNav, make_app

from music_grabber.subsonic import SubsonicError, call

SVG = b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>"


@pytest.fixture
def evil(tmp_path):
    """A server whose stream and cover answers the test picks."""
    nav, answers = FakeNav(PATHS), {}

    def handler(req):
        name = req.path.rsplit("/", 1)[-1]
        return answers[name] if name in answers else nav.handler(req)
    with FakeServer(handler) as srv:
        client, ops = make_app(tmp_path, navidrome_url=srv.url, navidrome_user="me", navidrome_pass="pw")
        yield client, ops, answers, srv


def link(client):
    return client.post("/api/player/stream", json={"path": PATHS[0]}, headers=H).json["url"]


def cover(client):
    """A signed cover link, as the starred page hands out."""
    return next(a["cover_url"] for a in client.get("/api/player/starred", headers=H).json["artists"])


def test_a_picture_with_script_or_too_large_is_not_served(evil, monkeypatch):
    client, _, answers, _ = evil
    answers["getStarred2"] = Reply(200, {"subsonic-response": {"status": "ok", "starred2": {
        "artist": [{"id": "a1", "name": "Nobody", "coverArt": "c1"}]}}})
    url = cover(client)
    answers["getCoverArt"] = Reply(200, raw=SVG, headers={"Content-Type": "image/svg+xml"})
    assert client.get(url).status_code == 502
    answers["getCoverArt"] = Reply(200, raw=b"\xff\xd8" + b"x" * 100, headers={"Content-Type": "image/jpeg"})
    r = client.get(url)
    assert r.status_code == 200 and r.mimetype == "image/jpeg" and len(r.data) == 102
    monkeypatch.setattr("music_grabber.player.MAX_COVER_BYTES", 50)
    assert client.get(url).status_code == 502


@pytest.mark.parametrize("claimed, served", [("audio/flac", "audio/flac"), ("application/ogg", "application/ogg"),
                                             ("image/svg+xml", "application/octet-stream"),
                                             ("application/xhtml+xml", "application/octet-stream")])
def test_a_stream_is_never_served_as_a_page(evil, claimed, served):
    client, _, answers, _ = evil
    answers["stream"] = Reply(200, raw=SVG, headers={"Content-Type": claimed})
    assert client.get(link(client)).mimetype == served


def test_a_redirect_to_another_host_is_refused_and_one_to_the_same_host_followed(evil):
    client, _, answers, srv = evil
    with FakeServer(lambda req: Reply(200, raw=b"INTERNAL", headers={"Content-Type": "audio/mpeg"})) as inner:
        answers["stream"] = Reply(302, headers={"Location": inner.url.replace("127.0.0.1", "localhost") + "/meta"})
        r = client.get(link(client))
        assert r.status_code == 502 and b"INTERNAL" not in r.data and not inner.requests
    answers["stream"] = Reply(302, headers={"Location": "/moved"})
    answers["moved"] = Reply(200, raw=b"audio", headers={"Content-Type": "audio/mpeg"})
    assert client.get(link(client)).data == b"audio"
    answers["ping"] = Reply(302, headers={"Location": "/rest/ping"})
    with pytest.raises(SubsonicError, match="too many"):
        call(srv.url, "ping", user="u", password="p")


def test_open_streams_leave_room_for_the_rest_of_the_app(evil, monkeypatch):
    client, _, answers, _ = evil
    answers["stream"] = Reply(200, raw=b"x" * 300_000, headers={"Content-Type": "audio/mpeg"})
    url = link(client)
    held = [client.get(url, buffered=False) for _ in range(10)]          # MAX_RELAYS
    busy = client.get(url)
    assert busy.status_code == 503 and busy.json["error"] == "busy"
    assert client.get("/healthz").status_code == 200
    held.pop().close()                                                   # never read: still gives its place back
    assert client.get(url).status_code == 200
    for r in held: r.close()
    answers["stream"] = Reply(500)
    for _ in range(12):                                                  # a failure holds no place either
        assert client.get(url).status_code == 502


def test_a_stream_link_dies_with_its_account(evil):
    client, ops, answers, srv = evil
    answers["stream"] = Reply(200, raw=b"audio", headers={"Content-Type": "audio/mpeg"})
    ops.create_first_admin("admin", "correct horse battery")
    user = ops.users_create("bob", "another long password", "user")["user"]["id"]
    token = ops.login("bob", "another long password")["token"]
    url = client.post("/api/player/stream", json={"path": PATHS[0]}, headers={"Authorization": f"Bearer {token}"}).json["url"]
    assert client.get(url).status_code == 200
    ops.users_delete(user)
    assert client.get(url).status_code == 409                            # not the installation's own login instead
