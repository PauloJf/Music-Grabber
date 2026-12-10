"""Filling a download's missing tags: from Deezer before the download (metadata_fill + the
worker), and from a confident Spotify match at enqueue (blanks only)."""

import os
import types

import pytest
from mutagen.id3 import ID3

from audio_fixtures import write_flac
from music_grabber import deezer_catalog as dc
from music_grabber import metadata_fill
from music_grabber.db import Database
from music_grabber.enqueue import enqueue_track
from music_grabber.matching import confident_match
from music_grabber.tagging import write_track_tags
from music_grabber.worker import GrabPipeline
from test_worker import FakeProvider, _config

# ── a fake Deezer ─────────────────────────────────────────────────────────────
ALBUMS = {
    "100": {"id": 100, "title": "Countdown To Extinction (Expanded Edition - Remastered)",
            "artist": {"name": "Megadeth"}, "release_date": "1992-07-14",
            "genres": {"data": [{"name": "Metal"}, {"name": "Rock"}]}},
    "200": {"id": 200, "title": "Peace Sells...But Who's Buying?", "artist": {"name": "Megadeth"},
            "release_date": "1986-09-19", "genres": {"data": [{"name": "Thrash Metal"}]}},
}
TRACKS = {
    "9": {"id": 9, "title": "Psychotron", "isrc": "USCA20400627", "duration": 282, "track_position": 9,
          "disk_number": 1, "artist": {"name": "Megadeth"},
          "album": {"id": 100, "title": ALBUMS["100"]["title"], "cover_xl": "https://cdn/x.jpg",
                    "release_date": "1992-07-14"}},
    "15": {"id": 15, "title": "Psychotron (Demo)", "isrc": "USCA20400645", "duration": 328, "track_position": 15,
           "disk_number": 1, "artist": {"name": "Megadeth"},
           "album": {"id": 100, "title": ALBUMS["100"]["title"]}},
    "2": {"id": 2, "title": "Wake Up Dead", "isrc": "USCA20400654", "duration": 217, "track_position": 1,
          "disk_number": 1, "artist": {"name": "Megadeth"},
          "album": {"id": 200, "title": ALBUMS["200"]["title"], "cover_xl": "https://cdn/p.jpg"}},
}


@pytest.fixture
def deezer(monkeypatch):
    calls = []

    def fake_get(path, params=None):
        calls.append(path)
        kind, _, ref = path.partition("/")
        if kind == "search":
            q = (params or {}).get("q", "").lower()
            hits = [t for t in TRACKS.values() if t["title"].lower().split(" (")[0] in q]
            return {"data": [{k: t[k] for k in ("id", "title", "duration", "artist", "album")} for t in hits]}
        if kind == "album":
            return ALBUMS.get(ref) or {"error": {"code": 800, "message": "no data"}}
        if ref.startswith("isrc:"):
            hit = next((t for t in TRACKS.values() if t["isrc"] == ref[5:]), None)
        else:
            hit = TRACKS.get(ref)
        return hit or {"error": {"code": 800, "message": "no data"}}

    monkeypatch.setattr(dc, "_get", fake_get)
    return calls


# ── confident_match ───────────────────────────────────────────────────────────
def test_bare_title_and_artist_can_be_a_confident_match_despite_a_typo():
    found = {"title": "Psychotron", "artist": "Megadeth", "duration_ms": 282000, "album": "X"}
    assert confident_match({"title": "Psychotron", "artist": "Megadeath"}, found)
    assert not confident_match({"title": "Psychotron", "artist": "Slayer"}, found)
    assert not confident_match({"title": "Psychotron", "artist": "Megadeth"},
                               {**found, "title": "Psychotron (Demo)"})
    # With a duration the full score decides: 49 s apart is not the same recording.
    assert not confident_match({"title": "Psychotron", "artist": "Megadeth", "duration_ms": 233000}, found)


# ── DeezerFill ────────────────────────────────────────────────────────────────
def test_typed_request_is_found_by_search_corrected_and_completed(deezer):
    item = {"title": "Psychotron", "artist": "Megadeath", "album_artist": "Megadeath"}
    ch = metadata_fill.DeezerFill().fill(item)
    assert ch == {"artist": "Megadeth", "album": ALBUMS["100"]["title"], "album_artist": "Megadeth",
                  "isrc": "USCA20400627", "duration_ms": 282000, "track_no": 9, "disc_no": 1, "year": 1992,
                  "cover_url": "https://cdn/x.jpg", "genre": "Metal; Rock"}


def test_deezer_id_fills_blanks_and_never_replaces_a_value(deezer):
    item = {"dz_track_id": "9", "title": "Psychotron", "artist": "Megadeth", "album": ALBUMS["100"]["title"],
            "album_artist": "Megadeth", "track_no": None, "year": 2004, "isrc": "USCA20400627"}
    ch = metadata_fill.DeezerFill().fill(item)
    assert ch["track_no"] == 9 and ch["genre"] == "Metal; Rock"
    assert "year" not in ch and "isrc" not in ch and "title" not in ch and "artist" not in ch


def test_isrc_on_another_album_fills_the_recording_but_not_the_album_details(deezer):
    item = {"title": "Wake Up Dead", "artist": "Megadeth", "album": "Greatest Hits: Back To The Start",
            "album_artist": "Megadeth", "track_no": 11, "isrc": "USCA20400654"}
    ch = metadata_fill.DeezerFill().fill(item)
    assert ch == {"duration_ms": 217000, "genre": "Thrash Metal"}     # no year 1986, no cover of another album


def test_unknown_or_unsure_song_changes_nothing(deezer):
    assert metadata_fill.DeezerFill().fill({"title": "Nothing Like It", "artist": "Nobody"}) == {}
    # Only the demo is found for this: a variant mismatch is not a confident match.
    assert metadata_fill.DeezerFill().fill({"title": "Psychotron (Live)", "artist": "Megadeth"}) == {}


def test_an_album_is_asked_for_once(deezer):
    fill = metadata_fill.DeezerFill()
    fill.fill({"dz_track_id": "9", "title": "Psychotron", "artist": "Megadeth"})
    fill.fill({"dz_track_id": "15", "title": "Psychotron (Demo)", "artist": "Megadeth"})
    assert deezer.count("album/100") == 1


def test_missing_lists_blank_fields():
    assert metadata_fill.missing({"album": "A", "genre": "Rock"}) == [
        "album_artist", "isrc", "duration_ms", "track_no", "disc_no", "year", "cover_url"]


# ── the worker ────────────────────────────────────────────────────────────────
class FakeFill:
    def __init__(self, changes=None, error=None):
        self.changes, self.error, self.seen = changes or {}, error, []

    def fill(self, item):
        self.seen.append(dict(item))
        if self.error:
            raise self.error
        return dict(self.changes)


def _bare(db, **kw):
    # A duration lets the fake provider's identical candidate auto-accept (a bare title + artist
    # would wait in the Inbox).
    return db.enqueue_grab({"title": "Psychotron", "artist": "Megadeath", "album_artist": "Megadeath",
                            "duration_ms": 282000, **kw})


def test_worker_fills_saves_notes_and_tags_the_file(tmp_path):
    cfg = _config(tmp_path, fill_metadata=True)
    db = Database(cfg["db_path"])
    item_id = _bare(db)
    fill = FakeFill({"artist": "Megadeth", "album": "Countdown", "album_artist": "Megadeth", "track_no": 9,
                     "year": 1992, "isrc": "USCA20400627", "genre": "Thrash Metal; Speed Metal"})
    pipe = GrabPipeline(cfg, db, providers=[FakeProvider()], metadata_fill=fill)
    assert pipe.process_item(db.get_grab_item(item_id)) == "done"

    row = db.get_grab_item(item_id)
    assert (row["artist"], row["album"], row["track_no"], row["year"], row["genre"]) == \
        ("Megadeth", "Countdown", 9, 1992, "Thrash Metal; Speed Metal")
    assert row["final_path"].replace("\\", "/").endswith("Megadeth/Countdown/09 - Psychotron.mp3")
    tags = ID3(row["final_path"])
    assert str(tags["TPE1"]) == "Megadeth" and str(tags["TSRC"]) == "USCA20400627"
    assert tags["TCON"].text == ["Thrash Metal", "Speed Metal"]
    events = [e["detail"] for e in db.get_grab_events(item_id)]
    assert any("matched on Deezer as Megadeth – Psychotron (was Megadeath – Psychotron)" in e for e in events)
    assert any(e.startswith("filled from Deezer: album, album artist, track number, year, ISRC, genre")
               for e in events)


def test_worker_skips_the_fill_when_off_or_nothing_is_missing(tmp_path):
    cfg = _config(tmp_path, fill_metadata=False)
    db = Database(cfg["db_path"])
    fill = FakeFill({"genre": "Rock"})
    GrabPipeline(cfg, db, providers=[FakeProvider()], metadata_fill=fill).process_item(db.get_grab_item(_bare(db)))
    assert fill.seen == []

    cfg["fill_metadata"] = True
    full = db.enqueue_grab({"title": "T", "artist": "A", "album": "Al", "album_artist": "A", "isrc": "USAAA0000001",
                            "duration_ms": 1000, "track_no": 1, "disc_no": 1, "year": 2000, "cover_url": "u",
                            "genre": "Rock", "spotify_track_id": "s9"})
    GrabPipeline(cfg, db, providers=[FakeProvider()], metadata_fill=fill).process_item(db.get_grab_item(full))
    assert fill.seen == []


def test_worker_carries_on_when_deezer_is_down(tmp_path):
    cfg = _config(tmp_path, fill_metadata=True)
    db = Database(cfg["db_path"])
    item_id = _bare(db)
    pipe = GrabPipeline(cfg, db, providers=[FakeProvider()], metadata_fill=FakeFill(error=RuntimeError("down")))
    assert pipe.process_item(db.get_grab_item(item_id)) == "done"
    assert db.get_grab_item(item_id)["artist"] == "Megadeath"
    assert any("not filled" in e["detail"] for e in db.get_grab_events(item_id))


def test_fill_metadata_is_on_by_default_and_a_setting(monkeypatch):
    from music_grabber.config import build_config
    from music_grabber.ops import SETTINGS
    monkeypatch.delenv("FILL_METADATA", raising=False)
    assert build_config()["fill_metadata"] is True
    assert SETTINGS["fill_metadata"] == ("bool", None)


# ── the genre tag ─────────────────────────────────────────────────────────────
def test_genre_is_written_to_flac_too(tmp_path):
    f = tmp_path / "s.flac"
    write_flac(f)
    assert write_track_tags(str(f), {"title": "T", "genre": "Metal; Rock"}) is None
    from mutagen.flac import FLAC
    assert FLAC(str(f))["genre"] == ["Metal", "Rock"]


# ── Spotify at enqueue: blanks only ───────────────────────────────────────────
class _Spotify:
    def __init__(self, results):
        self.results = results

    def is_connected(self):
        return True

    def search_tracks(self, q, limit=5):
        return self.results


def _sp(**kw):
    base = {"spotify_track_id": "sp", "title": "Psychotron", "artist": "Megadeth", "album": "Countdown",
            "album_artist": "Megadeth", "duration_ms": 282000, "isrc": "USCA20400627", "track_no": 9,
            "disc_no": 1, "year": 1992, "cover_url": "c"}
    return {**base, **kw}


def test_spotify_match_completes_and_corrects_a_bare_request(tmp_path):
    db = Database(str(tmp_path / "mg.db"))
    grabber = types.SimpleNamespace(client=_Spotify([_sp()]))
    row = db.get_grab_item(enqueue_track(db, grabber, {"title": "Psychotron", "artist": "Megadeath"}))
    assert (row["artist"], row["album"], row["album_artist"], row["track_no"], row["year"], row["isrc"]) == \
        ("Megadeth", "Countdown", "Megadeth", 9, 1992, "USCA20400627")


def test_spotify_match_on_another_album_keeps_the_requests_album_details(tmp_path):
    db = Database(str(tmp_path / "mg.db"))
    grabber = types.SimpleNamespace(client=_Spotify([_sp(title="Wake Up Dead", album="Peace Sells", track_no=1,
                                                         year=1986, duration_ms=217000, isrc="USCA20400654")]))
    row = db.get_grab_item(enqueue_track(db, grabber, {
        "title": "Wake Up Dead", "artist": "Megadeth", "album": "Greatest Hits: Back To The Start",
        "duration_ms": 217000, "track_no": 11, "year": None, "isrc": "USCA20400654"}, dz_track_id="77"))
    assert (row["album"], row["track_no"], row["year"]) == ("Greatest Hits: Back To The Start", 11, None)
    assert row["spotify_track_id"] == "sp" and row["dz_track_id"] == "77"


def test_spotify_match_never_blanks_a_value(tmp_path):
    db = Database(str(tmp_path / "mg.db"))
    grabber = types.SimpleNamespace(client=_Spotify([_sp(year=None, track_no=None)]))
    row = db.get_grab_item(enqueue_track(db, grabber, {
        "title": "Psychotron", "artist": "Megadeth", "album": "Countdown", "duration_ms": 282000,
        "track_no": 9, "year": 1992}))
    assert (row["track_no"], row["year"]) == (9, 1992)


def test_no_network_needed_by_default(tmp_path):
    # GrabPipeline without fill_metadata in its config never builds the Deezer filler.
    cfg = _config(tmp_path)
    db = Database(cfg["db_path"])
    pipe = GrabPipeline(cfg, db, providers=[FakeProvider()])
    assert pipe.process_item(db.get_grab_item(_bare(db))) == "done" and pipe._metadata_fill is None
    assert os.path.exists(db.get_grab_item(1)["final_path"])
