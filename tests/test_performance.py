"""What keeps the app quick on a big library: indexes that are used, a cached library view that notices every change,
pooled connections, paged and compressed answers. And that none of it changes the answers."""

import gzip
import sqlite3
import threading

import pytest
from test_api import H, TOKEN, app_ops, client  # noqa: F401  (fixtures)
from test_library_browse import ROWS, t

from music_grabber import library_browse as lb
from music_grabber.api import create_app
from music_grabber.db import Database
from music_grabber.library_covers import PRUNE_AFTER, CoverCache


@pytest.fixture
def db(tmp_path):
    d = Database(str(tmp_path / "mg.db"))
    yield d
    d.close()


# ── the database ──────────────────────────────────────────────────────────────
def test_an_isrc_lookup_uses_its_index_and_ignores_case(db):
    db.library_upsert([{**t("a.mp3", "A", "X", "Y"), "isrc": "usabc1234567"}])
    assert [r["path"] for r in db.library_find_by_isrc("USABC1234567")] == ["a.mp3"]
    with db._connect() as conn:
        plan = " ".join(r["detail"] for r in conn.execute(
            "EXPLAIN QUERY PLAN SELECT * FROM library_tracks WHERE isrc = ? COLLATE NOCASE", ("x",)))
    assert "idx_lt_isrc_nc" in plan


def test_connections_are_reused_but_never_shared(db):
    with db._connect() as a:
        with db._connect() as b:
            assert a is not b                            # nested blocks: one each, so neither commits the other's work
    with db._connect() as again:
        assert again in (a, b)


def test_a_failed_block_is_rolled_back_and_its_connection_dropped(db):
    with pytest.raises(sqlite3.IntegrityError):
        with db._connect() as conn:
            conn.execute("INSERT INTO app_counters (key, value) VALUES ('x', 1)")
            conn.execute("INSERT INTO app_counters (key, value) VALUES ('x', 2)")
    with db._connect() as other:
        assert other is not conn
        assert other.execute("SELECT 1 FROM app_counters WHERE key='x'").fetchone() is None


def test_many_threads_can_write_at_once(db):
    def work(): [db.bump_grabbed_total() for _ in range(20)]
    ts = [threading.Thread(target=work) for _ in range(8)]
    for x in ts: x.start()
    for x in ts: x.join()
    assert db.get_grabbed_total() == 160 and len(db._idle) <= db.MAX_IDLE


def test_the_backup_before_a_migration_includes_what_is_still_in_the_wal(tmp_path, monkeypatch):
    path = str(tmp_path / "mg.db")
    first = Database(path)                               # stays open: its last writes are only in the -wal file
    first.bump_grabbed_total(7)
    monkeypatch.setattr("music_grabber.db.base.__version__", "99.0")
    Database(path)
    with sqlite3.connect(path + ".bak-99.0") as bak:
        assert bak.execute("SELECT value FROM app_counters WHERE key='grabbed_total'").fetchone()[0] == 7


# ── the library view ──────────────────────────────────────────────────────────
def test_the_view_is_kept_until_the_library_changes_even_from_another_process(db):
    db.library_upsert(ROWS)
    view = db.library_view()
    assert db.library_view() is view
    db.enqueue_grab({"title": "unrelated", "artist": "x"})
    db.library_delete(["not there"])
    assert db.library_view() is view
    Database(db.db_path).library_upsert([t("new.mp3", "New", "Newcomer", "Debut")])      # as the CLI would
    assert "newcomer" in db.library_view().by_artist
    db.library_delete(["new.mp3"])
    assert "newcomer" not in db.library_view().by_artist


def test_what_a_caller_does_to_an_answer_stays_out_of_the_view(db):
    db.library_upsert(ROWS)
    view = db.library_view()
    for got in (lb.artists(view), lb.albums(view), lb.artist_page(view, "Dua Lipa")["albums"]):
        got[0].clear()
    assert lb.artists(view) == lb.artists(ROWS) and lb.albums(view) == lb.albums(ROWS)


def test_albums_sort(db):
    years = [a["year"] for a in lb.albums(ROWS, sort="newest")]
    assert years == sorted(years, reverse=True) and years == [a["year"] for a in lb.albums(ROWS, sort="oldest")][::-1]
    assert lb.albums(ROWS, sort="artist")[-1]["artist"] == "Various Artists"


def test_the_tracks_page_orders_and_searches_as_before(db):
    db.library_upsert([t("1.mp3", "b", "Zed", "B", no=2), t("2.mp3", "a", "zed", "B", no=1), t("3.mp3", "Não", "Ana", None)])
    rows, total = db.library_list("", 2, 0)
    assert [r["path"] for r in rows] == ["3.mp3", "2.mp3"] and total == 3
    assert "isrc" not in rows[0]
    assert [r["path"] for r in db.library_list("ana nao")[0]] == ["3.mp3"]
    assert db.library_list("%")[1] == 0


# ── the queue ─────────────────────────────────────────────────────────────────
def test_the_unfinished_filter_leaves_out_what_piles_up(client, app_ops):  # noqa: F811
    db = app_ops[1].db
    ids = {s: db.enqueue_grab({"title": s, "artist": "x"}) for s in ("done", "skipped", "failed", "awaiting_user", "pending")}
    for s, i in ids.items(): db.transition(i, s)
    r = client.get("/api/queue?status=unfinished", headers=H).json
    assert {i["status"] for i in r["items"]} == {"failed", "awaiting_user", "pending"}
    assert len(client.get("/api/queue", headers=H).json["items"]) == 5
    assert client.post("/api/queue/retry-failed", headers=H).json["requeued"] == 1
    item = client.get(f"/api/queue/{ids['failed']}", headers=H).json
    assert item["item"]["status"] == "pending" and item["events"][-1]["detail"] == "retry (all failed)"


def test_playlist_counts_do_not_take_a_queued_item_without_an_id_for_every_track_without_one(db):
    pid = db.add_playlist("PL", "Mix")
    db.sync_playlist_tracks(pid, [{"source_track_id": s, "spotify_track_id": sid, "title": s, "artist": "x", "position": i}
                                  for i, (s, sid) in enumerate([("s1", "s1"), ("local", None), ("s3", "s3")])])
    db.enqueue_grab({"title": "by hand", "artist": "y"})             # no Spotify id
    db.enqueue_grab({"title": "s1", "artist": "x", "spotify_track_id": "s1"})
    p = db.list_playlists()[0]
    assert (p["queued_count"], p["missing_count"], p["have_count"], p["indexed_count"]) == (1, 2, 0, 3)
    assert db.get_playlist(pid, with_counts=True)["queued_count"] == 1
    assert [x["derived_status"] for x in db.get_playlist_tracks(pid)] == ["queued", "missing", "missing"]


def test_download_progress_is_saved_once_a_second_and_at_the_end(db, monkeypatch):
    from types import SimpleNamespace

    from music_grabber import worker
    now, saved = [100.0], []
    monkeypatch.setattr(worker.time, "monotonic", lambda: now[0])
    pipe = SimpleNamespace(PROGRESS_EVERY=1.0, _stop_if_cancelled=lambda i: None, db=SimpleNamespace(update_grab=lambda i, progress: saved.append(progress)))
    report = worker.GrabPipeline._progress(pipe, 1)
    for f in (0.1, 0.2, 0.3): report(f)
    now[0] += 1
    report(0.4)
    report(1.0)
    assert saved == [0.1, 0.4, 1.0]


# ── the API ───────────────────────────────────────────────────────────────────
def test_albums_can_be_paged(client, app_ops):  # noqa: F811
    app_ops[1].db.library_upsert([t(f"{i}.mp3", "T", "A", f"Album {i}") for i in range(5)])
    everything = client.get("/api/library/albums", headers=H).json
    assert len(everything["albums"]) == everything["total"] == 5
    page = client.get("/api/library/albums?limit=2&offset=4", headers=H).json
    assert [a["title"] for a in page["albums"]] == ["Album 4"] and page["total"] == 5
    assert client.get("/api/library/albums?sort=nope", headers=H).status_code == 400
    assert client.get("/api/library/albums?limit=x", headers=H).status_code == 400


def test_big_json_is_compressed_for_clients_that_take_it(client, app_ops):  # noqa: F811
    app_ops[1].db.library_upsert([t(f"{i}.mp3", "T", "A", "L") for i in range(100)])
    plain = client.get("/api/library", headers=H)
    packed = client.get("/api/library", headers={**H, "Accept-Encoding": "gzip"})
    assert "Content-Encoding" not in plain.headers and packed.headers["Content-Encoding"] == "gzip"
    assert gzip.decompress(packed.data) == plain.data and len(packed.data) < len(plain.data) / 5
    assert "Accept-Encoding" in plain.headers["Vary"] and "Accept-Encoding" in packed.headers["Vary"]
    refused = client.get("/api/library", headers={**H, "Accept-Encoding": "gzip;q=0"})
    assert "Content-Encoding" not in refused.headers
    assert "Content-Encoding" not in client.get("/healthz", headers={"Accept-Encoding": "gzip"}).headers      # tiny


def test_ui_assets_are_compressed_and_still_revalidate(tmp_path, app_ops):  # noqa: F811
    (tmp_path / "ui" / "assets").mkdir(parents=True)
    (tmp_path / "ui" / "index.html").write_text("<!doctype html>")
    js = "console.log('hello');" * 500
    (tmp_path / "ui" / "assets" / "app-1.js").write_text(js)
    c = create_app(app_ops[1], TOKEN, str(tmp_path / "ui")).test_client()
    for _ in range(2):                                   # packed now, then from memory
        r = c.get("/assets/app-1.js", headers={"Accept-Encoding": "gzip"})
        assert gzip.decompress(r.data).decode() == js and "immutable" in r.headers["Cache-Control"]
        assert int(r.headers["Content-Length"]) == len(r.data)
    assert c.get("/assets/app-1.js").data.decode() == js
    again = c.get("/assets/app-1.js", headers={"Accept-Encoding": "gzip", "If-None-Match": r.headers["ETag"]})
    assert again.status_code == 304
    part = c.get("/assets/app-1.js", headers={"Accept-Encoding": "gzip", "Range": "bytes=0-9"})
    assert part.status_code == 206 and part.data.decode() == js[:10]


@pytest.mark.parametrize("path", ["star", "rate", "scrobble", "stream", "download", "bookmark"])
def test_a_json_body_that_is_not_an_object_is_no_server_error(client, path):  # noqa: F811
    for raw in ("[1]", '"x"', "7", "{broken"):
        assert client.post(f"/api/player/{path}", data=raw, content_type="application/json", headers=H).status_code < 500


# ── old covers ────────────────────────────────────────────────────────────────
def test_old_covers_are_dropped_at_most_once_a_day(tmp_path):
    cache = CoverCache(str(tmp_path), str(tmp_path / "covers"))
    (tmp_path / "covers").mkdir()
    old = tmp_path / "covers" / "gone.none"
    old.write_text("")
    now = old.stat().st_mtime
    assert cache._prune(lambda: now + 10) == 0
    assert cache._prune(lambda: now + PRUNE_AFTER + 1e6) == 1 and not old.exists()
    old.write_text("")
    assert cache._prune(lambda: now + PRUNE_AFTER + 1e6 + 60) == 0
