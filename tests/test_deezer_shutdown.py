"""Deezer's public catalogue going away: noticing, switching over, and carrying ids across."""

import pytest
import requests
from fake_open import DUA, REC, RG_NEW, RG_OLD, FakeOpen, no_limits
from test_api import H, TOKEN
from test_releases import ALBUMS, fake_get, lib_row
from test_ops import FakeClient

from music_grabber import catalog as cat_mod
from music_grabber import deezer_catalog as dc
from music_grabber.api import create_app
from music_grabber.catalog import CLOSED_AFTER, Catalog, valid_id
from music_grabber.db import Database
from music_grabber.id_bridge import IdBridge
from music_grabber.ops import Ops, OpsError
from music_grabber.releases import ReleaseTracker
from music_grabber.sync_engine import GrabberService


@pytest.fixture
def world(tmp_path, monkeypatch):
    no_limits(monkeypatch)
    monkeypatch.setattr("music_grabber.ratelimit.deezer_limiter.acquire", lambda: None)
    fake = FakeOpen()
    cat_mod.use(fake.catalog())
    cfg = {"db_path": str(tmp_path / "mg.db"), "music_dir": str(tmp_path / "music"), "provider_order": "ytdlp",
           "output_format": "mp3-128", "auto_accept_threshold": 0.85, "ask_threshold": 0.55, "api_token": TOKEN,
           "path_template": "{AlbumArtist}/{Album}/{TrackNo:02d} - {Title}.{ext}", "releases_enabled": True,
           "releases_refresh_hours": 24, "catalog": "auto"}
    svc = GrabberService(cfg, Database(cfg["db_path"]))
    svc.client = FakeClient()
    svc.sync.client = svc.client
    svc.releases = ReleaseTracker(cfg, svc.db)

    class W:
        pass
    w = W()
    w.fake, w.cfg, w.svc, w.db, w.ops = fake, cfg, svc, svc.db, Ops(svc, cfg)
    w.deezer = lambda fetch: monkeypatch.setattr(dc, "_fetch", fetch)
    w.deezer(fake_get)
    return w


def gone(path, params=None):
    raise requests.ConnectionError("no such host")


def refused(path, params=None):
    resp = requests.Response()
    resp.status_code = 403
    raise requests.HTTPError("403", response=resp)


# ── noticing ──────────────────────────────────────────────────────────────────
def test_three_failed_connections_then_nobody_waits_for_deezer(world):
    calls = []
    world.deezer(lambda p, q=None: calls.append(p) or gone(p))
    for _ in range(10):
        with pytest.raises(Exception):
            dc._get("track/1")
    assert dc.health.down and len(calls) == 3


def test_a_refusal_counts_at_once_and_a_quota_or_missing_song_never(world):
    world.deezer(lambda p, q=None: {"error": {"code": 4, "message": "Quota limit exceeded"}})
    dc._get("x")
    world.deezer(lambda p, q=None: {"error": {"code": 800, "message": "no data"}})
    dc._get("x")
    assert dc.health.failures == 0
    world.deezer(refused)
    with pytest.raises(requests.HTTPError):
        dc._get("x")
    assert dc.health.down and dc.health.reason == "HTTP 403"


def test_an_access_error_inside_a_200_counts_too(world):
    world.deezer(lambda p, q=None: {"error": {"type": "OAuthException", "message": "An active access token must be used", "code": 200}})
    with pytest.raises(dc.DeezerDown):
        dc._get("x")
    assert dc.health.down


def test_a_web_page_in_place_of_the_api_counts(world):
    def html(path, params=None):
        raise ValueError("Expecting value: line 1 column 1")
    world.deezer(html)
    for _ in range(3):
        with pytest.raises(Exception):
            dc._get("x")
    assert dc.health.down


def test_probes_are_spaced_out_and_deezer_can_come_back():
    now = [0.0]
    h = dc.Health(clock=lambda: now[0])
    h.failed("HTTP 403", definite=True)
    assert not h.probe_due()
    now[0] = 301
    assert h.probe_due()
    h.failed("HTTP 403")
    now[0] = 700
    assert not h.probe_due()                        # the pause doubled
    h.worked()
    assert not h.down and h.failures == 0


# ── switching ─────────────────────────────────────────────────────────────────
def test_pages_switch_at_once_but_the_background_pass_waits(world):
    dc.health.failed("HTTP 403", definite=True)
    assert Catalog(world.cfg, world.db).open_now()
    assert not Catalog(world.cfg, world.db, background=True).open_now()
    assert world.ops.browse_search("houdini")["results"][0]["dz_id"] == "it501"
    assert world.ops.status()["catalog"]["deezer"] == "down"


def test_the_first_search_after_the_shutdown_is_answered_too(world):
    world.deezer(gone)
    assert world.ops.browse_search("houdini")["results"] and not dc.health.down


def test_the_setting_decides_over_everything(world):
    world.cfg["catalog"] = "open"
    assert Catalog(world.cfg, world.db).open_now()
    world.cfg["catalog"] = "deezer"
    dc.health.failed("x", definite=True)
    assert not Catalog(world.cfg, world.db).open_now()
    with pytest.raises(OpsError) as e:
        world.ops.browse_search("houdini")
    assert e.value.code == "deezer_unreachable"


def test_a_day_of_silence_closes_deezer_for_good(world):
    c = Catalog(world.cfg, world.db)
    world.deezer(refused)
    dc.answers()
    c.tick(now=1000)
    c.tick(now=1000 + CLOSED_AFTER - 1)
    assert not c.closed()
    dc.health.reset()                               # a restart in between: the day keeps counting
    c.tick(now=1000 + CLOSED_AFTER + 1)
    assert c.closed() and Catalog(world.cfg, world.db, background=True).open_now()
    assert c.status()["deezer"] == "closed"
    world.deezer(fake_get)
    dc.health.reset()
    c.tick(now=9_999_999)
    assert c.closed()                               # ids have moved: no going back by itself
    assert world.ops.settings_update({"catalog": "deezer"})["ok"] and not c.closed()


def test_a_short_outage_is_forgotten(world):
    c = Catalog(world.cfg, world.db)
    world.deezer(refused)
    dc.answers()
    c.tick(now=1000)
    world.deezer(lambda p, q=None: {"country": "Portugal"})
    dc.health.reset()
    c.tick(now=2000)
    assert world.db.counter("deezer_down_since") == 0 and not c.open_now()


def test_our_own_broken_connection_does_not_close_deezer(world):
    c = Catalog(world.cfg, world.db)
    world.deezer(gone)
    world.fake.down.add("mb")
    dc.health.failed("x", definite=True)
    c.tick(now=1000)
    c.tick(now=1000 + 10 * CLOSED_AFTER)
    assert not c.closed()


# ── ids ───────────────────────────────────────────────────────────────────────
def test_ids():
    assert all(valid_id(i) for i in ("7", DUA, "it501"))
    assert not any(valid_id(i) for i in ("", None, "abc", "it", "7; DROP", DUA + "x", "../7", "٣"))


def seed(w):
    """A library with Dua Lipa under her Deezer id 7: one release dismissed, one announced, followed by user 5."""
    w.db.library_upsert([lib_row(i, "Dua Lipa", "GBAHT2000001") for i in range(4)])
    w.db.save_artist_map("dua lipa", "Dua Lipa", "7", 1.0, "isrc", image_url="https://cdn-images.dzcdn.net/d.jpg")
    albums = [dc.album_view(a) for a in ALBUMS["7"]]
    w.db.save_albums("7", "Dua Lipa", albums)
    w.db.save_releases("7", "Dua Lipa", albums)
    w.db.set_artist_pref(5, "7", "Dua Lipa", {"follow": True, "hide_suggestions": True})
    w.db.dismiss_item(5, "release", "701")
    w.db.dismiss_item(5, "album", "702")


def test_ids_are_saved_while_deezer_still_answers(world):
    seed(world)
    item = world.db.enqueue_grab({"title": "Houdini", "artist": "Dua Lipa", "dz_track_id": "4242"})
    world.db.dismiss_item(5, "song", "4243")
    world.deezer(lambda p, q=None: {"id": int(p.split("/")[1]), "title": "Houdini", "isrc": "GBAHT2000001",
                                    "artist": {"id": 7, "name": "Dua Lipa"}} if p.startswith("track/42") else fake_get(p, q))
    IdBridge(world.db, Catalog(world.cfg, world.db, background=True)).step()
    assert world.db.catalog_id("artist", "7")["mbid"] == DUA
    assert world.db.get_grab_item(item)["isrc"] == "GBAHT2000001"
    assert world.db.dismissed_songs(5) == [{"title": "Houdini", "artist": "Dua Lipa"}]
    assert world.db.get_artist_map("dua lipa")["dz_artist_id"] == "7"                 # nothing in use has changed
    n = len(world.fake.calls)
    IdBridge(world.db, Catalog(world.cfg, world.db, background=True)).step()
    assert len(world.fake.calls) == n                                                # and it is not asked again


def test_an_artist_moves_with_everything_that_belongs_to_it(world):
    seed(world)
    world.cfg["catalog"] = "open"
    bridge = IdBridge(world.db, Catalog(world.cfg, world.db, background=True))
    assert bridge.step() is True and bridge.step() is False
    row = world.db.get_artist_map("dua lipa")
    assert row["dz_artist_id"] == DUA and row["image_url"].endswith("d.jpg")          # the photo stays
    pref = world.db.get_artist_prefs(5)
    assert [(p["dz_artist_id"], p["follow"], p["hide_suggestions"]) for p in pref] == [(DUA, 1, 1)]
    assert RG_NEW in world.db.dismissed_refs(5, "release") and RG_OLD in world.db.dismissed_refs(5, "album")
    assert not world.db.albums_of("7") and {a["title"] for a in world.db.albums_of(DUA)} == {"New Album", "Old Album", "Live Cut"}
    assert not world.db.unnotified_releases("0000")                                   # the back catalogue is not news


def test_an_artist_nobody_can_name_stays_and_is_not_asked_again(world):
    world.db.save_artist_map("prince", "Prince", "9", 0.8, "name")
    world.cfg["catalog"] = "open"
    bridge = IdBridge(world.db, Catalog(world.cfg, world.db, background=True))
    bridge.step()
    n = len(world.fake.calls)
    assert bridge.step() is False and len(world.fake.calls) == n
    assert world.db.get_artist_map("prince")["dz_artist_id"] == "9"
    assert world.db.artists_to_poll("9999", 10, no_deezer=True) == []


def test_new_releases_and_suggestions_work_without_deezer(world):
    seed(world)
    world.cfg["catalog"] = "open"
    world.deezer(gone)
    world.fake.routes["mb/release-group"] = lambda p: {"release-group-count": 1, "release-groups": [
        {"id": RG_NEW, "title": "Brand New", "primary-type": "Album", "first-release-date": "2999-01-01"}]}
    world.svc.releases.bridge.step()
    out = world.svc.releases.refresh(force=True)
    assert out["ok"] and out["polled"] == 1
    assert [r["title"] for r in world.ops.releases_feed(5, 0)["releases"]] == ["Brand New"]
    assert not dc.health.failures                                                    # Deezer was never asked


def test_a_deezer_link_still_opens(world):
    seed(world)
    dc.health.failed("HTTP 403", definite=True)
    assert world.ops.browse_artist("7")["artist"]["dz_id"] == DUA
    assert world.ops.browse_album("701")["album"]["dz_id"] == RG_NEW                  # by the title it had
    with pytest.raises(OpsError) as e:
        world.ops.browse_album("999999")
    assert e.value.code == "catalog_unreachable" and "Search" in str(e.value)


# ── the rest of the app ───────────────────────────────────────────────────────
def test_requests_from_other_apps_with_a_deezer_id(world):
    world.cfg["catalog"] = "open"
    out = world.ops.request_track({"dz_id": "123", "title": "Houdini", "artist": "Dua Lipa"}, "tagger")
    item = world.db.get_grab_item(out["id"])
    assert out["result"] == "queued" and not item["dz_track_id"]
    with pytest.raises(OpsError) as e:
        world.ops.request_track({"dz_id": "124"}, "tagger")
    assert e.value.http == 404
    world.db.save_catalog_id("track", "125", isrc="GBAHT2000001", name="Houdini", artist="Dua Lipa")
    assert world.ops.request_track({"dz_id": "125", "force": True}, "other")["result"] == "already_queued"


def test_queueing_an_open_album_carries_isrcs_and_checks_them(world):
    world.cfg["catalog"] = "open"
    t = {"dz_id": REC, "title": "Houdini", "artist": "Dua Lipa", "isrc": "GBAHT2000001"}
    bad = {"dz_id": "it9", "title": "Other", "artist": "Dua Lipa", "isrc": "<script>"}
    ids = world.ops.browse_queue([t, bad])["item_ids"]
    assert [world.db.get_grab_item(i)["isrc"] or "" for i in ids] == ["GBAHT2000001", ""]


def test_api_accepts_open_ids_and_reports_the_catalogue(world):
    world.cfg["catalog"] = "open"
    http = create_app(world.ops, TOKEN).test_client()
    assert http.get(f"/api/browse/artist/{DUA}", headers=H).get_json()["artist"]["name"] == "Dua Lipa"
    assert http.get(f"/api/browse/track/{REC}/preview", headers=H).get_json()["url"].endswith("501.m4a")
    assert http.put(f"/api/artist-prefs/{DUA}", headers=H, json={"follow": True}).status_code == 200
    assert http.put("/api/artist-prefs/nonsense", headers=H, json={"follow": True}).status_code == 400
    assert http.get("/api/status", headers=H).get_json()["catalog"] == {"mode": "open", "active": "open", "deezer": "ok", "since": None}


# ── downloads ─────────────────────────────────────────────────────────────────
def test_deezer_py_cannot_retry_forever():
    from music_grabber.providers.deezer import DeezerSilent, _limit_retries
    calls = []

    class Session:
        def request(self, method, url, **kw):
            calls.append(kw["timeout"])
            raise requests.ConnectionError("gone")
    s = Session()
    _limit_retries(s)

    def like_deezer_py():
        try:
            return s.request("GET", "https://api.deezer.com/search", params={"q": "x"}, timeout=30)
        except requests.ConnectionError:
            return like_deezer_py()
    with pytest.raises(DeezerSilent):
        like_deezer_py()
    assert calls == [15, 15, 15]


def test_the_real_client_is_the_one_that_is_limited(monkeypatch):
    pytest.importorskip("streamrip")
    from music_grabber.providers.deezer import DeezerProvider, DeezerSilent
    client = DeezerProvider({"deezer_arl": "x"})._make_client()
    monkeypatch.setattr("deezer.api.sleep", lambda s: None)
    monkeypatch.setattr("requests.adapters.HTTPAdapter.send", lambda *a, **k: gone("x"))
    with pytest.raises(DeezerSilent):
        client.client.api.search_track("x")


def test_the_provider_steps_aside_while_the_catalogue_is_down():
    from music_grabber.providers.base import TrackMeta
    from music_grabber.providers.deezer import CATALOGUE_DOWN, DeezerProvider
    dc.health.failed("HTTP 403", definite=True)
    p = DeezerProvider({"deezer_arl": "x"})
    p._client_factory = lambda arl: pytest.fail("Deezer was searched")
    res = p.search(TrackMeta(title="t", artist="a", isrc="GBAHT2000001"))
    assert list(res) == [] and res.note == CATALOGUE_DOWN
