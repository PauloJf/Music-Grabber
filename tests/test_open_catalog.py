"""The catalogue without Deezer: MusicBrainz, ListenBrainz and iTunes in deezer_catalog's shapes."""

import pytest
from fake_open import DUA, REC, REC_SIM, RG_NEW, SIM, FakeOpen, no_limits, song

from music_grabber.deezer_catalog import CatalogError
from music_grabber.itunes import Itunes, ItunesError
from music_grabber.metadata_fill import OpenFill
from music_grabber.ratelimit import RateLimiter

TRACK_KEYS = {"dz_id", "title", "artist", "artist_id", "album", "album_id", "duration_ms", "preview_url", "cover_url",
              "explicit", "track_no", "disc_no", "year"}


@pytest.fixture
def fake(monkeypatch):
    no_limits(monkeypatch)
    return FakeOpen()


def test_song_search_is_itunes_with_previews(fake):
    t = fake.catalog().search("track", "houdini")[0]
    assert TRACK_KEYS <= set(t)
    assert (t["dz_id"], t["artist_id"], t["album_id"], t["year"]) == ("it501", "it77", "it88", 2024)
    assert t["preview_url"].startswith("https://audio-ssl.itunes.apple.com/") and "300x300bb" in t["cover_url"]


def test_song_search_falls_back_to_musicbrainz_when_itunes_refuses(fake):
    fake.down.add("it")
    t = fake.catalog().search("track", "Dua Houdini")[0]
    assert TRACK_KEYS <= set(t) and t["dz_id"] == REC and t["preview_later"] is True
    assert (t["album"], t["album_id"]) == ("New Album", RG_NEW)                       # not the live album it is also on
    query = next(p["query"] for path, p in fake.calls if path == "mb/recording")
    assert query == '(recording:"Dua" OR artist:"Dua") AND (recording:"Houdini" OR artist:"Houdini")'


def test_deezers_advanced_search_form_is_read_as_words(fake):
    fake.catalog().search("track", 'artist:"Dua Lipa" track:"Houdini"')
    assert next(p["term"] for path, p in fake.calls if path == "it/search") == "Dua Lipa Houdini"


def test_everything_down_is_a_catalog_error_not_an_empty_page(fake):
    fake.down.update({"it", "mb"})
    for kind in ("track", "album", "artist"):
        with pytest.raises(CatalogError):
            fake.catalog().search(kind, "houdini")


def test_artist_page(fake):
    page = fake.catalog().artist_page(DUA)
    assert page["artist"]["name"] == "Dua Lipa"
    assert [(a["title"], a["kind"]) for a in page["albums"]] == [("New Album", "album"), ("Live Cut", "live"), ("Old Album", "album")]
    assert [t["title"] for t in page["top"]] == ["Houdini"]
    assert [(a["dz_id"], a["name"]) for a in page["related"]] == [(SIM, "Dojja")]       # not the artist itself


def test_artist_page_survives_listenbrainz_being_down(fake):
    fake.down.add("lb")
    page = fake.catalog().artist_page(DUA)
    assert page["albums"] and page["top"] == page["related"] == [] and page["missing"] == ["related", "top"]


def test_albums_that_could_not_be_read_are_not_shown_as_none(fake):
    fake.routes["mb/release-group"] = 503
    page = fake.catalog().artist_page(DUA)
    assert page["albums"] == [] and page["missing"] == ["albums"] and page["top"]


def test_only_official_releases_are_asked_for(fake):
    fake.catalog().artist_albums(DUA)
    assert next(p for path, p in fake.calls if path == "mb/release-group")["release-group-status"] == "website-default"


def test_album_page_takes_the_usual_edition_not_the_longest(fake):
    page = fake.catalog().album_page(RG_NEW)
    assert page["album"]["track_count"] == 2 and page["album"]["year"] == 2024
    assert [t["title"] for t in page["tracks"]] == ["T1 2024-05-03", "T2 2024-05-03"]
    assert page["tracks"][0]["isrc"] == "GBAHT2000001" and page["tracks"][1]["track_no"] == 2


def test_an_itunes_single_loses_apples_suffix(fake):
    page = fake.catalog().album_page("it88")
    assert (page["album"]["title"], page["album"]["kind"]) == ("Houdini", "single")
    assert page["tracks"][0]["album"] == "Houdini"


def test_a_name_shared_by_two_artists_is_not_guessed(fake):
    cat = fake.catalog()
    assert cat.match_artist("Prince") == (None, 0.0, "none")
    assert cat.match_artist("Dua Lipa") == (DUA, 0.8, "name")
    assert cat.match_artist("Dua Lipa", ["GBAHT2000001"])[2] == "isrc"
    assert cat.match_artist("Anything", (), "7") == (DUA, 1.0, "link")


def test_mixes_take_what_people_play(fake):
    assert [t["dz_id"] for t in fake.catalog().artist_radio(DUA)] == [REC_SIM]          # 500 listens, before the one with 1


def test_preview_of_a_musicbrainz_song_comes_from_itunes(fake):
    assert fake.catalog().track_preview_url(REC).endswith("/501.m4a")
    fake.down.add("it")
    assert fake.catalog().track_preview_url(REC) == ""


def test_answers_are_kept_but_failures_are_not(fake):
    cat = fake.catalog()
    fake.down.add("mb")
    with pytest.raises(CatalogError):
        cat.artist_albums(DUA)
    fake.down.clear()
    assert cat.artist_albums(DUA)
    n = len(fake.calls)
    assert cat.artist_albums(DUA) and len(fake.calls) == n


# ── iTunes' limits ────────────────────────────────────────────────────────────
def test_itunes_goes_quiet_for_a_minute_after_a_refusal(monkeypatch):
    no_limits(monkeypatch)
    now, calls = [0.0], []

    class R:
        status_code = 403

    it = Itunes(get=lambda *a, **k: calls.append(1) or R(), clock=lambda: now[0])
    for _ in range(3):
        with pytest.raises(ItunesError):
            it.search("song", "x")
    assert len(calls) == 1
    now[0] = 61
    with pytest.raises(ItunesError):
        it.search("song", "x")
    assert len(calls) == 2


def test_try_acquire_never_waits():
    lim = RateLimiter(max_calls=2, period=60)
    assert [lim.try_acquire() for _ in range(3)] == [True, True, False]


# ── tag filling ───────────────────────────────────────────────────────────────
def test_fill_from_a_bare_title_and_artist(fake):
    got = OpenFill(fake.catalog()).fill({"title": "houdini", "artist": "Dua Lipa"})
    assert got["title"] == "Houdini" and got["album"] == "New Album" and got["genre"] == "Pop"
    assert (got["track_no"], got["disc_no"], got["year"]) == (3, 1, 2024) and "1000x1000bb" in got["cover_url"]


def test_fill_by_isrc_keeps_another_albums_numbers_out(fake):
    got = OpenFill(fake.catalog()).fill({"title": "Houdini", "artist": "Dua Lipa", "isrc": "GBAHT2000001", "album": "Summer Hits 2024",
                                         "duration_ms": 185000})
    assert "track_no" not in got and "album" not in got and got.get("genre") == "Pop"


def test_fill_without_itunes_still_uses_musicbrainz(fake):
    fake.down.add("it")
    got = OpenFill(fake.catalog()).fill({"title": "Houdini", "artist": "Dua Lipa", "isrc": "GBAHT2000001"})
    assert got["album"] == "New Album" and got["year"] == 2024 and got["cover_url"].endswith("/front-1200")


def test_fill_reports_silence_and_unknown_songs_differently(fake):
    assert OpenFill(fake.catalog()).fill({"title": "Nothing", "artist": "Nobody"}) == {}
    fake.down.update({"it", "mb"})
    with pytest.raises(Exception):
        OpenFill(fake.catalog()).fill({"title": "Nothing", "artist": "Nobody"})


def test_fill_does_not_take_a_different_song(fake):
    fake.routes["it/search"] = {"results": [song(title="Houdini (Live)")]}
    fake.routes["mb/recording"] = {"recordings": []}
    assert OpenFill(fake.catalog()).fill({"title": "Houdini", "artist": "Dua Lipa"}) == {}
