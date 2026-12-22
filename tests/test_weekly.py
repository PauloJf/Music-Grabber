"""The Me page: the account's photo, and weeks of listening read from Wrapped's cache."""

from datetime import date, datetime, timezone

import pytest
import test_api
from test_accounts import bearer, setup_admin
from test_wrapped import FakeLB, lst, service, ts

from music_grabber.listenbrainz import ListenBrainzError
from music_grabber.stats import STATS_TZ
from music_grabber.weekly import Weeks, bounds, monday

app_ops = test_api.app_ops
NOW = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)        # a Wednesday; its week starts on the 21st


@pytest.fixture
def db(app_ops):
    return app_ops[1].db


def weeks(db, raw, now=NOW):
    svc, clock = service(db, FakeLB(raw), now)
    return Weeks(svc), clock, svc


def test_weeks_run_monday_to_sunday_and_follow_the_clock_change():
    assert monday(date(2026, 12, 27)) == date(2026, 12, 21) == monday(date(2026, 12, 21))
    hours = lambda d: (bounds(d, STATS_TZ)[1].timestamp() - bounds(d, STATS_TZ)[0].timestamp()) / 3600  # noqa: E731
    assert [hours(date(2026, 3, 23)), hours(date(2026, 10, 19)), hours(date(2026, 12, 21))] == [167, 169, 168]


def test_the_list_has_one_line_per_week_with_plays(db):
    w, _, _ = weeks(db, [lst(ts(2026, 12, 22, 9), "A", "Argy"), lst(ts(2026, 12, 20, 23, 59), "B", "Bach"),
                         lst(ts(2026, 12, 14, 0, 0), "C", "Bach"), lst(ts(2025, 12, 30, 9), "D", "Prince"),
                         lst(ts(2026, 1, 2, 9), "E", "Prince"), lst(ts(2024, 5, 1, 9), "Old", "Nobody")])
    out = w.listing("paulo")
    assert out["state"] == "ready" and out["current"] == "2026-12-21"
    assert [(x["start"], x["end"], x["plays"], x["top_artist"]) for x in out["weeks"]] == [
        ("2026-12-21", "2026-12-27", 1, "Argy"), ("2026-12-14", "2026-12-20", 2, "Bach"),
        ("2025-12-29", "2026-01-04", 2, "Prince")]                         # one week across New Year
    assert out["weeks"][1]["minutes"] == 7


def test_a_week_in_progress_is_compared_with_the_same_point_of_the_last_one(db):
    raw = [lst(ts(2026, 12, 21, 9), "A", "Argy"), lst(ts(2026, 12, 14, 9), "B", "Bach"), lst(ts(2026, 12, 18, 9), "B2", "Bach"),
           lst(ts(2026, 12, 7, 9), "C", "Bach")]
    w, _, _ = weeks(db, raw)
    now = w.week("paulo", date(2026, 12, 21))
    assert now["in_progress"] and now["stats"]["total_listens"] == 1 and now["previous"]["plays"] == 1    # Friday's not yet
    last = w.week("paulo", date(2026, 12, 14))
    assert not last["in_progress"] and last["stats"]["total_listens"] == 2 and last["previous"]["plays"] == 1
    assert now["new"] == {"count": 1, "since": "2025-01-01", "top": [{"name": "Argy", "plays": 1}]} and last["new"]["count"] == 0
    assert w.week("paulo", w.first())["previous"] is None and w.week("paulo", w.first())["new"] is None


def test_the_first_days_of_january_need_both_years(db):
    raw = [lst(ts(2026, 12, 29, 9), "A"), lst(ts(2027, 1, 1, 9), "B")]
    w, _, svc = weeks(db, raw, datetime(2027, 1, 2, 12, tzinfo=timezone.utc))
    real = svc._fetch
    svc._fetch = lambda user, year, *a: (_ for _ in ()).throw(ListenBrainzError("down")) if year == 2027 else real(user, year, *a)
    assert w.listing("paulo")["state"] == "error"                             # this year unread: no half week shown
    assert w.week("paulo", date(2026, 12, 28))["state"] == "error"
    svc._fetch = real
    out = w.listing("paulo", force=True)
    assert out["weeks"][0]["start"] == "2026-12-28" and out["weeks"][0]["plays"] == 2


def test_a_failed_read_is_reported_before_it_is_tried_again(db):
    svc, clock = service(db, FakeLB([]), NOW)
    jobs = []
    svc._spawn = jobs.append                                               # like the real one: runs later
    assert svc.year("ghost", 2026)["state"] == "fetching"
    jobs.pop()()
    out = svc.year("ghost", 2026)
    assert out["state"] == "error" and "no such user" in out["error"] and not jobs
    clock["now"] = datetime(2026, 12, 23, 12, 2, tzinfo=timezone.utc)
    assert svc.year("ghost", 2026)["state"] == "fetching" and len(jobs) == 1


def test_api(app_ops):
    app, ops = app_ops
    client = app.test_client()
    h = bearer(setup_admin(client))
    ops._wrapped, _ = service(ops.db, FakeLB([lst(ts(2026, 12, 22, 9), "A", "Argy")]), NOW)
    assert client.get("/api/weeks", headers=h).json["listenbrainz_user"] == ""
    assert client.get("/api/weeks/current", headers=h).json["error"] == "no_listenbrainz_user"
    client.patch("/api/me/prefs", json={"listenbrainz_user": "paulo"}, headers=h)
    assert client.get("/api/weeks", headers=h).json["weeks"][0]["plays"] == 1
    r = client.get("/api/weeks/current", headers=h).json
    assert r["start"] == "2026-12-21" and r["tracks"][0]["title"] == "A" and r["tracks"][0]["play"] is None
    assert client.post("/api/weeks/refresh", headers=h).status_code == 200
    assert client.get("/api/weeks/nope", headers=h).status_code == 400
    for bad in ("2026-12-22", "2026-12-28", "2020-01-06"):                 # not a Monday, not yet, too far back
        assert client.get(f"/api/weeks/{bad}", headers=h).status_code == 404
    assert client.get("/api/weeks").status_code == 401


def test_profile_photo(app_ops):
    import base64
    app, ops = app_ops
    client = app.test_client()
    h = bearer(setup_admin(client))
    url = lambda raw, kind="image/jpeg": f"data:{kind};base64,{base64.b64encode(raw).decode()}"  # noqa: E731
    good = url(b"\xff\xd8\xff\xe0 a small jpeg")
    assert client.put("/api/me/avatar", json={"image": good}, headers=h).json["avatar"] == good
    me = client.get("/api/me", headers=h).json["user"]
    assert me["avatar"] == good
    for bad in (url(b"<svg onload=alert(1)>", "image/svg+xml"), url(b"<html>"), "https://example.com/a.jpg", "data:image/jpeg;base64,@@",
                url(b"\xff\xd8\xff" + b"0" * 100_001), 5):
        r = client.put("/api/me/avatar", json={"image": bad}, headers=h)
        assert r.status_code == 400 and r.json["error"] == "invalid_image"
    assert client.get("/api/me", headers=h).json["user"]["avatar"] == good
    ops.db.delete_user(me["id"])
    assert ops.db.get_avatar(me["id"]) == ""
