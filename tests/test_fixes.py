"""Faults found in the December 2026 review of finding, filing and completing music."""

import shutil
import sqlite3
import threading
import time

import pytest
import requests
from fake_servers import FakeServer
from test_library_index import _track
from test_ops import FakeClient
from test_player import H, PATHS, FakeNav, household, make_app, nav  # noqa: F401  (fixtures)
from test_worker import FakeProvider, _config, _enqueue

from music_grabber import catalog, library_browse, spotify, suggest
from music_grabber import deezer_catalog as dc
from music_grabber import path_template as pt
from music_grabber.db import Database
from music_grabber.library import FilesystemSource, LibraryEntry, LibraryIndex, LibraryTrack
from music_grabber.matching import score
from music_grabber.metadata_fill import DeezerFill
from music_grabber.ops import Ops, OpsError
from music_grabber.providers.base import ProviderCandidate
from music_grabber.releases import ReleaseTracker
from music_grabber.sync_engine import GrabberService
from music_grabber.text import normalize_artist, normalize_title
from music_grabber.worker import GrabPipeline, GrabPool


@pytest.fixture
def ops(tmp_path):
    cfg = {**_config(tmp_path), "provider_order": "ytdlp"}
    svc = GrabberService(cfg, Database(cfg["db_path"]))
    svc.client = svc.sync.client = FakeClient(connected=False)
    return Ops(svc, cfg)


def row(path, title, album, artist="Band", n=1, **kw):
    return {"path": path, "title": title, "artist": artist, "album": album, "album_artist": artist, "track_no": n, "disc_no": 1,
            "year": 2017, "duration_ms": 200000, "isrc": None, "change_token": "x", "source": "filesystem", "spotify_track_id": None,
            "norm_title": normalize_title(title), "norm_artist": normalize_artist(artist), **kw}


def wait_for(what, seconds=8):
    end = time.monotonic() + seconds
    while not what() and time.monotonic() < end: time.sleep(0.02)
    return what()


class Source(FakeProvider):
    """A provider that finds the song (and ``others``) and fails to download what is in ``broken``."""

    def __init__(self, name, broken=(), others=()):
        super().__init__()
        self.name, self.broken, self.others, self.asked, self.got = name, broken, others, 0, []

    def search(self, meta, limit=8):
        self.asked += 1
        return [ProviderCandidate(provider=self.name, provider_track_id="good", title=meta.title, artist=meta.artist, album=meta.album,
                                  duration_ms=meta.duration_ms, isrc=meta.isrc),
                *(ProviderCandidate(provider=self.name, provider_track_id=t, title=t, artist="Relax", duration_ms=36000000) for t in self.others)]

    def download(self, cand, dest_dir, progress_cb=None):
        if cand.provider_track_id in self.broken:
            raise RuntimeError("not available on this account")
        self.got.append(cand.provider_track_id)
        return super().download(cand, dest_dir, progress_cb)


# ── downloading (1, 2, 8, 14, 15) ──────────────────────────────────────────────────────
def test_the_next_provider_is_asked_when_the_first_cannot_download(tmp_path):
    cfg = _config(tmp_path)
    db, first, second = Database(cfg["db_path"]), Source("deezer", broken=["good"]), Source("ytdlp")
    pipe, item = GrabPipeline(cfg, db, providers=[first, second]), _enqueue(db)
    assert pipe.process_item(db.get_grab_item(item)) == "done"
    assert (first.asked, second.asked, second.got) == (1, 1, ["good"]) and db.get_grab_item(item)["provider"] == "ytdlp"


def test_a_poor_match_is_never_downloaded_unasked(tmp_path):
    cfg = _config(tmp_path)
    db, src = Database(cfg["db_path"]), Source("ytdlp", broken=["good"], others=["10 hours of rain"])
    pipe, item = GrabPipeline(cfg, db, providers=[src]), _enqueue(db)
    assert pipe.process_item(db.get_grab_item(item)) == "awaiting_user" and src.got == []
    rain = next(c for c in db.get_grab_candidates(item) if c["title"] == "10 hours of rain")
    assert rain["score"] < 0.85                                        # it is there to be picked by hand


def test_with_nothing_else_to_pick_from_it_fails(tmp_path):
    cfg = _config(tmp_path)
    db = Database(cfg["db_path"])
    pipe, item = GrabPipeline(cfg, db, providers=[Source("ytdlp", broken=["good"])]), _enqueue(db)
    assert pipe.process_item(db.get_grab_item(item)) == "failed" and "not available" in db.get_grab_item(item)["error"]


def test_a_worker_outlives_a_database_error(tmp_path, monkeypatch):
    cfg = _config(tmp_path)
    db = Database(cfg["db_path"])
    pool, real, n = GrabPool(cfg, db), db.claim_next_grab, []

    def flaky():
        n.append(1)
        if len(n) == 1:
            raise sqlite3.OperationalError("database or disk is full")
        return real()
    monkeypatch.setattr(db, "claim_next_grab", flaky)
    monkeypatch.setattr(pool._stop, "wait", lambda s: pool._stop.is_set() or time.sleep(0.01))
    pool.pipeline.providers = [FakeProvider()]
    item = _enqueue(db)
    pool.start()
    try:
        assert wait_for(lambda: db.get_grab_item(item)["status"] == "done")
    finally:
        pool.stop()


def test_a_song_whose_work_folder_cannot_be_made_fails_instead_of_hanging(tmp_path):
    cfg = _config(tmp_path)
    db = Database(cfg["db_path"])
    pipe, item = GrabPipeline(cfg, db, providers=[FakeProvider()]), _enqueue(db)
    shutil.rmtree(pipe.grab_tmp, ignore_errors=True)
    open(pipe.grab_tmp, "w").close()
    assert pipe.process_item(db.get_grab_item(item)) == "failed" == db.get_grab_item(item)["status"]


def test_two_runs_of_one_song_do_not_share_a_folder(tmp_path):
    """The first run is still telling about the Inbox when the person picks a result: its clean-up is not the second's."""
    cfg = _config(tmp_path)
    db, told, fetched, first_over = Database(cfg["db_path"]), threading.Event(), threading.Event(), threading.Event()

    class Slow(FakeProvider):
        def download(self, *a, **kw):
            out = super().download(*a, **kw)
            fetched.set()
            first_over.wait(5)
            return out

    class Notify:
        def send_grabber(self, *a, **kw):
            told.set()
            fetched.wait(5)
    pipe, item = GrabPipeline(cfg, db, providers=[Slow(quality_match=False)], notifier=Notify()), _enqueue(db)
    t = threading.Thread(target=lambda: (pipe.process_item(db.get_grab_item(item)), first_over.set()))
    t.start()
    assert told.wait(5)
    db.update_grab(item, chosen_candidate_id=db.get_grab_candidates(item)[0]["id"])            # what Ops.inbox_choose does
    db.transition(item, "pending", "chosen")
    assert pipe.process_item(db.get_grab_item(item)) == "done"
    t.join()


# ── whole albums (3, 7, 19) ────────────────────────────────────────────────────────────
def big_album(n, discs=1, artist="Various Artists"):
    """Deezer's answers for an album of ``n`` songs: the album itself carries only the first 25, without their places."""
    each = n // discs
    full = [{"id": 1000 + i, "title": f"Song {i}", "duration": 100 + i, "track_position": i % each + 1, "disk_number": i // each + 1,
             "artist": {"id": 60 + i % 3, "name": f"Singer {i % 3}"}} for i in range(n)]
    head = {"id": 1, "title": "Now 100", "nb_tracks": n, "record_type": "compile", "release_date": "2018-01-01", "artist": {"id": 5, "name": artist},
            "tracks": {"data": [{k: v for k, v in t.items() if k not in ("track_position", "disk_number")} for t in full[:25]]}}

    def get(path, params=None):
        if path == "album/1":
            return head
        if path == "album/1/tracks":
            start = (params or {}).get("index", 0)
            return {"data": full[start:start + min((params or {}).get("limit", 25), 50)], "total": n}
        raise AssertionError(path)
    return get, full


def test_completing_a_long_album_queues_exactly_what_is_missing(ops, monkeypatch):
    get, full = big_album(130, discs=2)
    monkeypatch.setattr(dc, "_get", get)
    ops.db.library_upsert([row(f"N/{i}.mp3", full[i]["title"], "Now 100", full[i]["artist"]["name"], full[i]["track_position"],
                               disc_no=full[i]["disk_number"], duration_ms=full[i]["duration"] * 1000) for i in (0, 70, 129)])
    page = ops.browse_album("1")
    assert len(page["tracks"]) == 130 and [t["dz_id"] for t in page["tracks"] if t["state"]["kind"] == "library"] == ["1000", "1070", "1129"]
    out = ops.browse_queue_album("1")
    assert out["queued"] == 127 == len(out["item_ids"]) and len(out["results"]) == 130
    items = [ops.db.get_grab_item(i) for i in out["item_ids"]]
    assert {i["dz_track_id"] for i in items} == {str(t["id"]) for t in full} - {"1000", "1070", "1129"}
    assert {i["album_artist"] for i in items} == {"Various Artists"} and {i["artist"] for i in items} == {"Singer 0", "Singer 1", "Singer 2"}
    last = next(i for i in items if i["dz_track_id"] == "1128")
    assert (last["disc_no"], last["track_no"]) == (2, 64)
    assert ops.browse_queue_album("1")["queued"] == 0                                             # once


def test_half_an_album_is_not_passed_off_as_the_whole(monkeypatch):
    for n, fails in ((130, True), (20, False)):
        get, _ = big_album(n)
        monkeypatch.setattr(dc, "_get", lambda p, params=None, get=get: {"error": {"code": 4, "message": "quota"}} if p.endswith("/tracks") else get(p, params))
        if fails:
            with pytest.raises(dc.CatalogError): dc.album_page("1")
        else:
            assert len(dc.album_page("1")["tracks"]) == 20


def test_tracks_sent_one_by_one_keep_their_limit(ops):
    with pytest.raises(OpsError):
        ops.browse_queue([{"title": f"T{i}", "artist": "A"} for i in range(101)])
    with pytest.raises(OpsError) as e:
        ops.browse_queue(["not a track"])
    assert e.value.code == "invalid_track"


LP = [("Interlude", 30000), ("Song", 200000), ("Interlude", 61000), ("Song (Mono)", 201000)]


def lp():
    return [{"dz_id": str(i), "title": t, "artist": "Band", "album": "LP", "album_id": "7", "album_artist": "Band", "duration_ms": d, "track_no": i, "disc_no": 1}
            for i, (t, d) in enumerate(LP, 1)]


def test_songs_of_one_album_with_one_name_are_all_queued_and_told_apart(ops):
    assert ops.browse_queue(lp())["queued"] == 4
    for q in ops.db.get_queue(): ops.db.transition(q["id"], "skipped")
    ops.db.library_upsert([row("LP/1.mp3", "Interlude", "LP", n=1, duration_ms=30000), row("LP/2.mp3", "Song", "LP", n=2)])
    out = ops._states(lp())
    assert [t["state"]["kind"] == "library" for t in out] == [True, True, False, False]
    assert [t["state"]["play"]["path"] for t in out[:2]] == ["LP/1.mp3", "LP/2.mp3"]


def test_a_guests_song_is_filed_with_the_album(monkeypatch):
    track = {"id": 3, "title": "Duet", "duration": 100, "isrc": "X", "track_position": 2, "disk_number": 1, "artist": {"name": "Guest"},
             "album": {"id": 1, "title": "Now 100"}}
    monkeypatch.setattr(dc, "_get", lambda p, params=None: track if p == "track/3" else {"id": 1, "title": "Now 100", "artist": {"name": "Various Artists"}})
    item = {"dz_track_id": "3", "title": "Duet", "artist": "Guest", "album": "Now 100", "album_artist": "Guest"}
    assert DeezerFill().fill(item)["album_artist"] == "Various Artists"


def test_a_request_with_an_id_alone_gets_a_name(ops, tmp_path, monkeypatch):
    track = {"id": 3, "title": "Real Title", "duration": 100, "isrc": "USUG11904206", "artist": {"name": "Real Artist"}, "album": {"id": 1, "title": "LP"}}
    monkeypatch.setattr(dc, "_get", lambda p, params=None: track if p.startswith("track/") else {"id": 1, "title": "LP", "artist": {"name": "Real Artist"}})
    got = DeezerFill().fill({"isrc": "USUG11904206", "title": "", "artist": ""})
    assert (got["title"], got["artist"]) == ("Real Title", "Real Artist")
    assert ops.queue_add({"isrc": "USUG11904206"})
    with pytest.raises(OpsError): ops.queue_add({"artist": "Somebody"})
    # and when no catalogue knows it, what the provider found
    cfg = {**_config(tmp_path), "fill_metadata": False}
    db = Database(cfg["db_path"])

    class P(FakeProvider):
        def search(self, meta, limit=8):
            return [ProviderCandidate(provider="fake", provider_track_id="1", title="Found Title", artist="Found Artist", isrc=meta.isrc)]
    item = db.enqueue_grab({"spotify_track_id": "s9", "isrc": "USUG11904207"})
    assert GrabPipeline(cfg, db, providers=[P()]).process_item(db.get_grab_item(item)) == "done"
    assert "Found Artist" in db.get_grab_item(item)["final_path"] and "Found Title" in db.get_grab_item(item)["final_path"]


# ── the library (4, 5, 6, 12, 17) ──────────────────────────────────────────────────────
def test_the_library_is_read_without_spotify_and_a_filed_song_is_in_it_at_once(tmp_path):
    cfg = {**_config(tmp_path), "provider_order": "ytdlp", "library_index": "filesystem"}
    svc = GrabberService(cfg, Database(cfg["db_path"]))
    svc.client = svc.sync.client = FakeClient(connected=False)
    svc.sync.index = svc.index = LibraryIndex(svc.db, FilesystemSource(cfg["music_dir"]), root=cfg["music_dir"])
    _track(tmp_path / "music", "Band/LP/01 - One.flac", title="One", artist="Band", album="LP")
    assert svc.sync.sync_all() is True and svc.db.library_count() == 1
    svc.pool.pipeline.providers = [FakeProvider()]
    item = _enqueue(svc.db)
    assert svc.pool.pipeline.process_item(svc.db.get_grab_item(item)) == "done"
    assert svc.db.library_count() == 2


def test_only_files_a_scan_would_see_are_added(tmp_path):
    db = Database(str(tmp_path / "mg.db"))
    root = tmp_path / "music"
    song = _track(root, "Band/One.flac", title="One", artist="Band")
    index = LibraryIndex(db, FilesystemSource(str(root)), root=str(root))
    outside, hidden = _track(tmp_path / "other", "x.flac", title="X"), _track(root, ".trash/y.flac", title="Y")
    assert [index.add_file(str(p)) for p in (song, outside, hidden)] == [True, False, False] and db.library_count() == 1


@pytest.mark.parametrize("a, b, same", [
    ("Led Zeppelin", "Led Zeppelin II", False), ("Led Zeppelin", "Led Zeppelin", True), ("Parachutes", "Parachutes (Deluxe Edition)", True),
    ("Rumours", "Rumours (2004 Remaster)", True), ("Weezer", "Weezer (Blue Album)", False), ("Greatest Hits", "Greatest Hits II", False)])
def test_an_album_is_only_its_own_editions(a, b, same):
    key = lambda t: " ".join(t.lower().replace("(", "").replace(")", "").split())  # noqa: E731
    assert suggest.same_album(key(a), key(b)) is same


def test_having_one_album_does_not_hide_its_sequels(ops):
    ops.db.library_upsert([row(f"LZ/{i}.mp3", f"T{i}", "Led Zeppelin", "Led Zeppelin", i) for i in range(1, 10)])
    albums = [{"dz_id": str(n), "title": t, "track_count": 9, "kind": "album"} for n, t in enumerate(("Led Zeppelin", "Led Zeppelin II", "Led Zeppelin IV"), 1)]
    ops._ownership("Led Zeppelin", albums)
    assert [a["own_state"] for a in albums] == ["full", "none", "none"]


def test_titles_made_of_signs_are_not_all_one(ops):
    rows = [row(f"{a}/{i}.mp3", f"S{a}{i}", a, "Ed Sheeran", i) for a in "÷+=" for i in (1, 2)]
    assert sorted(a["title"] for a in library_browse.albums(rows)) == sorted("÷+=")
    assert [t["path"] for t in library_browse.album_page(rows, "Ed Sheeran", "÷")["tracks_list"]] == ["÷/1.mp3", "÷/2.mp3"]
    ops.db.library_upsert(rows)
    albums = [{"dz_id": "1", "title": "÷", "track_count": 2, "kind": "album"}, {"dz_id": "2", "title": "-", "track_count": 2, "kind": "album"}]
    ops._ownership("Ed Sheeran", albums)
    assert [a["own_state"] for a in albums] == ["full", "none"]
    a = {"title": "÷", "artist": "Ed Sheeran", "duration_ms": 100000}
    assert score(a, dict(a))[0] > 0.85 > score(a, {**a, "title": "+", "duration_ms": 240000})[0]


def test_a_downloaded_song_that_was_deleted_can_be_had_again(ops, tmp_path):
    song = {"dz_id": "9", "title": "Song", "artist": "Band", "album": "LP"}
    item = ops.browse_queue([dict(song)])["item_ids"][0]
    file = tmp_path / "song.mp3"
    file.write_bytes(b"x")
    ops.db.update_grab(item, final_path=str(file))
    ops.db.transition(item, "done")
    assert ops.browse_queue([dict(song)])["queued"] == 0
    file.unlink()
    assert ops.browse_queue([dict(song)])["queued"] == 1


def test_changing_where_the_library_is_read_from_leaves_no_doubles(tmp_path):
    class Server:
        name = "opensubsonic"
        def scan(self, known):
            yield LibraryEntry("LP/01-01 - One.mp3", "h", LibraryTrack(path="LP/01-01 - One.mp3", title="One", artist="Band", album="LP"))
    db = Database(str(tmp_path / "mg.db"))
    db.library_upsert([row("LP/01 - One.mp3", "One", "LP")])
    LibraryIndex(db, Server()).refresh()
    assert [t["path"] for t in db.library_list()[0]] == ["LP/01-01 - One.mp3"]


# ── catalogues and Spotify failing (9, 10, 18) ─────────────────────────────────────────
def tracker(tmp_path, dead, error):
    db = Database(str(tmp_path / "mg.db"))
    t = ReleaseTracker({"releases_enabled": True, "suggest_songs": True, "suggest_plays": False, "suggest_stars": False, "suggest_artists": False}, db)

    def answer(fn):
        def ask(i, *a):
            if i in dead: raise error
            return fn(i)
        return ask
    t.cat.artist_albums = answer(lambda i: [{"dz_id": "9" + i, "title": "New", "kind": "album", "release_date": time.strftime("%Y-%m-%d"),
                                             "cover_url": "", "track_count": 1}])
    t.cat.artist_info = answer(lambda i: {"image_url": "x"})
    t.cat.artist_radio = answer(lambda i: [{"dz_id": "5" + i, "title": "S" + i, "artist": "Z" + i, "artist_id": "z"}])
    for i in range(1, 11):
        db.library_upsert([row(f"{i}/{k}.mp3", f"t{k}", "al", f"Artist{i}", k) for k in range(4)])
        db.save_artist_map(f"artist{i}", f"Artist{i}", str(i), 1, "isrc", active=True)
    return db, t


def test_artists_gone_from_the_catalogue_do_not_stop_the_others(tmp_path):
    db, t = tracker(tmp_path, {"1", "2", "3"}, dc.NotThere("no data"))
    t.refresh()
    assert len(db.release_feed(0, "2000")) == 7


def test_failures_only_end_the_round_when_they_follow_each_other(tmp_path):
    db, t = tracker(tmp_path, {"2", "4", "6", "8"}, catalog.CatalogError("quota"))
    t.refresh()
    assert len(db.release_feed(0, "2000")) == 6


def test_one_artist_without_a_mix_does_not_empty_the_suggestions(tmp_path):
    db, t = tracker(tmp_path, {"1"}, catalog.CatalogError("quota"))
    t.refresh()
    assert db.song_suggestions(0)


def test_deezers_no_data_is_an_answer(monkeypatch):
    monkeypatch.setattr(dc, "_get", lambda *a: {"error": {"code": 800, "message": "no data"}})
    with pytest.raises(dc.NotThere): dc.artist_albums("1")
    monkeypatch.setattr(dc, "_get", lambda *a: {"error": {"code": 4, "message": "quota"}})
    with pytest.raises(dc.CatalogError) as e: dc.artist_albums("1")
    assert not isinstance(e.value, dc.NotThere)


def test_an_artist_page_shows_every_album(monkeypatch):
    def get(path, params=None):
        if path == "artist/9":
            return {"id": 9, "name": "B", "nb_album": 180}
        start, n = (params or {}).get("index", 0), (params or {}).get("limit", 25)
        return {"data": [{"id": i, "title": f"A{i}"} for i in range(1, 181)][start:start + min(n, 100)] if path.endswith("/albums") else [], "total": 180}
    monkeypatch.setattr(dc, "_get", get)
    assert len(dc.artist_page("9")["albums"]) == 180


class Connected(spotify.SpotifyClient):
    def is_connected(self): return True
    def _bearer(self): return "x"


def test_spotify_being_unreachable_is_said_and_not_tried_in_a_loop(ops, monkeypatch):
    def down(*a, **k): raise requests.ConnectionError("no route")
    monkeypatch.setattr(spotify.requests, "get", down)
    sync, n = ops.svc.sync, []
    ops.db.add_playlist("PL1", "a")
    ops.svc.client = sync.client = Connected({}, ops.db)
    monkeypatch.setattr(sync.index, "refresh", lambda: n.append(1) or {})
    with pytest.raises(spotify.SpotifyError, match="unreachable"): sync.client.get_playlist_meta("PL1")
    with pytest.raises(OpsError): ops.playlist_add("PL9")
    real = sync._stop.wait
    monkeypatch.setattr(sync._stop, "wait", lambda s=None: real(0.01))
    sync.start()
    assert wait_for(lambda: n)
    time.sleep(0.3)
    sync.stop()
    assert len(n) == 1 and "unreachable" in sync.last_error


def test_spotify_answering_with_a_page_is_an_error_not_a_crash(ops, monkeypatch):
    class Page:
        status_code, text, headers = 200, "<html>", {}
        def json(self): raise ValueError("no JSON")
    monkeypatch.setattr(spotify.requests, "get", lambda *a, **k: Page())
    with pytest.raises(spotify.SpotifyError, match="not JSON"): Connected({}, ops.db).get_playlist_meta("PL1")


def test_the_catalogue_check_failing_does_not_end_the_thread(tmp_path, monkeypatch):
    db, t = tracker(tmp_path, set(), None)
    n = []
    t.config["releases_enabled"] = False

    def tick():
        n.append(1)
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(t.cat, "tick", tick)
    monkeypatch.setattr(t.bridge, "step", lambda: True)
    real = t._wake.wait
    monkeypatch.setattr(t._wake, "wait", lambda s=None: real(0.01))
    monkeypatch.setattr(t._stop, "wait", lambda s=None: time.sleep(0.01) or t._stop.is_set())
    t.start()
    try:
        assert wait_for(lambda: len(n) > 2)
    finally:
        t.stop()


# ── names of files (11) ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("title", ["Symphony No. 9 " + "Allegro assai " * 20, "Концерт для фортепиано " * 12, "交響曲" * 70, "🎵" * 90])
def test_a_long_name_keeps_its_ending_and_fits_the_disk(tmp_path, title):
    name = pt.render("{AlbumArtist}/{TrackNo:02d} - {Title}.{ext}", {"title": title, "artist": "B", "track_no": 4}, "mp3").split("/")[-1]
    assert name.startswith("04 - ") and name.endswith(".mp3") and len(name) <= 180 and len(name.encode()) <= 200
    (tmp_path / f".mg_part_{name[:-4]} (2).mp3.part").write_bytes(b"")                          # the longest it gets


# ── the queue (13) ─────────────────────────────────────────────────────────────────────
def test_a_song_asked_for_four_times_at_once_is_queued_once(tmp_path):
    db = Database(str(tmp_path / "mg.db"))
    for n in range(15):
        bar, out = threading.Barrier(4), []

        def ask(n=n, bar=bar, out=out):
            bar.wait()
            out.append(db.enqueue_grab({"title": f"T{n}", "artist": "A"}))
        threads = [threading.Thread(target=ask) for _ in range(4)]
        for t in threads: t.start()
        for t in threads: t.join()
        assert len([x for x in out if x]) == 1


def test_a_song_queued_by_name_is_not_queued_again_from_spotify(tmp_path):
    db = Database(str(tmp_path / "mg.db"))
    song = {"title": "Song", "artist": "Band", "album": "LP", "duration_ms": 200000}
    assert db.enqueue_grab(song) and not db.enqueue_grab({**song, "spotify_track_id": "s1"})
    assert db.enqueue_grab({**song, "title": "Another", "spotify_track_id": "s2"})


# ── the music server gives a song a new id (16) ────────────────────────────────────────
def test_a_song_with_a_new_id_on_the_server_is_found_again(household):  # noqa: F811
    fake, srv, client, ops, ana, _ = household
    old = fake.handler

    def strict(req):                                    # like Navidrome: a song it does not know is an error 70
        if req.path.rsplit("/", 1)[-1] in ("getSong", "star", "scrobble") and req.query.get("id") not in {s["id"] for s in fake.songs}:
            return {"subsonic-response": {"status": "failed", "error": {"code": 70, "message": "not found"}}}
        return old(req)
    with FakeServer(strict) as nav2:
        ops.config["navidrome_url"] = nav2.url
        path = PATHS[1]
        post = lambda what, **kw: client.post(f"/api/player/{what}", json={"path": path, **kw}, headers=H)  # noqa: E731
        assert "nd-1" in post("stream").json["url"]
        for what, kw in (("star", {"starred": True}), ("scrobble", {"submission": True}), ("stream", {})):
            song = next(s for s in fake.songs if s["id"].startswith("nd-1"))
            song["id"] = song["id"] + "x"
            r = post(what, **kw)
            assert r.status_code == 200, (what, r.json)
        assert song["id"] in r.json["url"] and client.get(r.json["url"]).status_code == 200
        fake.songs.remove(song)                         # really gone: one more look, then said
        assert post("star", starred=True).status_code in (404, 409, 502)
