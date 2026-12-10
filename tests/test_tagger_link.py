"""The BPM Tagger account link: which BPM Tagger account an account maps to, the claims queued when it
queues music, and how the sender settles them against a fake BPM Tagger. No real network."""

from datetime import datetime, timedelta, timezone

import pytest
from fake_servers import FakeServer, Reply
from test_integration_api import H, env, _fake  # noqa: F401  (fixtures)

from music_grabber import tagger_link as tl
from music_grabber.db import Database
from music_grabber.db.claims import song_key

PW = "correct horse battery"


def _user(ops, name="ana"):
    ops.users_create(name, PW, "user")
    return ops.login(name, PW)


# ── which account ─────────────────────────────────────────────────────────────
def test_same_server():
    assert tl.same_server("http://bpm-tagger:5000/", "HTTP://BPM-Tagger:5000")
    assert tl.same_server("https://bpm.example", "https://bpm.example:443")
    assert not tl.same_server("http://bpm-tagger:5000", "http://navidrome:4533")
    assert not tl.same_server("", "")


def test_owner_from_the_library_login_or_the_admins_choice(tmp_path):
    db = Database(str(tmp_path / "mg.db"))
    cfg = {"bpm_tagger_url": "http://bpm-tagger:5000"}
    uid = db.create_user("ana", "x", "user")["id"]
    assert tl.owner_for(db, cfg, uid) == (None, None)
    db.set_user_subsonic(uid, "http://navidrome:4533", "ana.nd", "pw")       # a Navidrome login proves nothing
    assert tl.owner_for(db, cfg, uid) == (None, None)
    db.set_user_subsonic(uid, "http://bpm-tagger:5000/", "Ana", "pw")
    assert tl.owner_for(db, cfg, uid) == ("Ana", "library_login")
    # An empty login URL means the installation's default server (LIBRARY_URL with opensubsonic).
    db.set_user_subsonic(uid, "", "ana2", "pw")
    assert tl.owner_for(db, {**cfg, "library_index": "opensubsonic", "library_url": "http://bpm-tagger:5000"},
                        uid) == ("ana2", "library_login")
    db.set_user_prefs(uid, {"tagger_account": "anabela"})
    assert tl.owner_for(db, cfg, uid) == ("anabela", "manual")
    assert tl.owner_for(db, cfg, None) == (None, None)


def test_admin_sets_and_clears_the_account(env):  # noqa: F811
    ops, client = env
    _user(ops)
    uid = next(u["id"] for u in ops.users_list()["users"] if u["username"] == "ana")
    r = client.patch(f"/api/users/{uid}", json={"tagger_account": " anabela "}, headers=H)
    assert r.status_code == 200 and r.json["user"]["tagger_account"] == "anabela"
    assert r.json["user"]["tagger_source"] == "manual"
    listed = {u["username"]: u for u in client.get("/api/users", headers=H).json["users"]}
    assert listed["ana"]["tagger_account"] == "anabela"
    r = client.patch(f"/api/users/{uid}", json={"tagger_account": ""}, headers=H)
    assert r.json["user"]["tagger_account"] is None
    assert client.patch(f"/api/users/{uid}", json={"tagger_account": 5}, headers=H).status_code == 400
    assert client.patch(f"/api/users/{uid}", json={"tagger_account": "x" * 81}, headers=H).status_code == 400


def test_only_admins_see_or_set_the_link(env):  # noqa: F811
    ops, client = env
    tok = _user(ops)["token"]
    a = {"Authorization": f"Bearer {tok}"}
    assert client.get("/api/users/tagger-accounts", headers=a).status_code == 403
    assert client.get("/api/users/tagger-accounts", headers=H).json["configured"] is False


# ── claims queued from Browse ─────────────────────────────────────────────────
def test_queueing_as_a_linked_account_records_claims(env):  # noqa: F811
    ops, client = env
    tok = _user(ops)["token"]
    uid = ops.session_user(tok)["id"]
    ops.users_update(uid, {"tagger_account": "anabela"})
    a = {"Authorization": f"Bearer {tok}"}
    r = client.post("/api/browse/queue", headers=a, json={"force": True, "tracks": [
        {"dz_id": "101", "title": "Levitating", "artist": "Dua Lipa"}]})
    assert r.status_code == 200
    item = ops.queue_list()["items"][0]
    assert item["requested_by"] == "ana" and item["requested_for"] == "anabela"
    claims = ops.db.due_tagger_claims()
    assert [(c["owner"], c["title"], c["artist"]) for c in claims] == [("anabela", "Levitating", "Dua Lipa")]
    # Already owned: nothing to download, but the claim still goes to their library.
    client.post("/api/browse/queue", headers=a, json={"tracks": [
        {"dz_id": "9", "title": "Owned", "artist": "X", "state": {"kind": "library"}}]})
    assert {c["title"] for c in ops.db.due_tagger_claims()} == {"Levitating", "Owned"}


def test_unlinked_accounts_and_the_api_token_record_no_claims(env):  # noqa: F811
    ops, client = env
    tok = _user(ops)["token"]
    for h in ({"Authorization": f"Bearer {tok}"}, H):
        client.post("/api/browse/queue", headers=h, json={"force": True, "tracks": [
            {"dz_id": "101", "title": "Levitating", "artist": "Dua Lipa"}]})
    assert ops.db.due_tagger_claims() == []


def test_claims_dedupe_per_owner_and_song(tmp_path):
    db = Database(str(tmp_path / "mg.db"))
    assert db.add_tagger_claim("ana", {"title": "Song", "artist": "Band"})
    assert not db.add_tagger_claim("ana", {"title": "song", "artist": "band"})     # same song, still pending
    assert db.add_tagger_claim("rui", {"title": "Song", "artist": "Band"})
    assert not db.add_tagger_claim("ana", {"title": "", "artist": ""})
    assert song_key({"isrc": "gbaht2000001", "title": "x"}) == "isrc:GBAHT2000001"
    cid = db.due_tagger_claims()[0]["id"]
    db.settle_tagger_claim(cid, "done", "added")
    assert db.add_tagger_claim("ana", {"title": "Song", "artist": "Band"})          # asked again: re-armed


# ── sending them ──────────────────────────────────────────────────────────────
def _tagger(results=None, status=200):
    def handler(req):
        if req.path == "/api/v1/accounts":
            return {"accounts": [{"owner": "player:3", "username": "anabela", "role": "member",
                                  "enabled": True, "whole_pool": False}]}
        if req.path == "/api/v1/library-items":
            if status != 200:
                return Reply(status, {"error": "unknown_owner" if status == 400 else "x", "message": "no"})
            body = req.json()
            return {"ok": True, "results": [results.get(t.get("title"), {"result": "not_found"})
                                            for t in body["tracks"]]}
        return Reply(404, raw=b"<html>")
    return FakeServer(handler)


def _sender(tmp_path, url, clock=None):
    db = Database(str(tmp_path / "mg.db"))
    cfg = {"bpm_tagger_url": url, "bpm_tagger_api_key": "bpt_secret"}
    return db, tl.ClaimSender(cfg, db, clock=clock)


def test_sender_settles_found_songs_and_retries_the_rest(tmp_path):
    with _tagger({"A": {"result": "added"}, "B": {"result": "removed_by_owner"}}) as srv:
        db, sender = _sender(tmp_path, srv.url)
        for t in ("A", "B", "C"):
            db.add_tagger_claim("anabela", {"title": t, "artist": "X"})
        stats = sender.run_once()
        assert stats == {"added": 1, "final": 1, "retry": 1, "expired": 0}
        call = srv.calls("/api/v1/library-items")[0]
        assert call.headers["Authorization"] == "Bearer bpt_secret"
        assert call.json()["for_owner"] == "anabela"
        assert db.tagger_claim_counts() == {"done": 2, "pending": 1}
        assert sender.run_once()["retry"] == 0              # C waits its delay before the next try


def test_sender_expires_old_claims(tmp_path):
    later = datetime.now(timezone.utc) + timedelta(days=tl.CLAIM_MAX_DAYS + 1)
    with _tagger({}) as srv:
        db, sender = _sender(tmp_path, srv.url, clock=lambda: later)
        db.add_tagger_claim("anabela", {"title": "Gone", "artist": "X"})
        assert sender.run_once()["expired"] == 1
        assert db.tagger_claim_counts() == {"expired": 1}


def test_sender_drops_claims_for_an_unknown_owner(tmp_path):
    with _tagger({}, status=400) as srv:
        db, sender = _sender(tmp_path, srv.url)
        db.add_tagger_claim("ghost", {"title": "S", "artist": "X"})
        sender.run_once()
        assert db.tagger_claim_counts() == {"failed": 1}


def test_sender_keeps_claims_when_bpm_tagger_is_down(tmp_path):
    db, sender = _sender(tmp_path, "http://127.0.0.1:9")
    db.add_tagger_claim("anabela", {"title": "S", "artist": "X"})
    assert sender.run_once()["retry"] == 1 and "did not answer" in sender.last_error
    assert db.tagger_claim_counts() == {"pending": 1}


def test_sender_says_when_bpm_tagger_is_too_old(tmp_path):
    with FakeServer(lambda req: Reply(404, raw=b"<html>")) as old:
        db, sender = _sender(tmp_path, old.url)
        db.add_tagger_claim("anabela", {"title": "S", "artist": "X"})
        sender.run_once()
        assert "update it" in sender.last_error and db.tagger_claim_counts() == {"pending": 1}


def test_sender_is_inert_until_configured(tmp_path):
    db = Database(str(tmp_path / "mg.db"))
    db.add_tagger_claim("anabela", {"title": "S", "artist": "X"})
    assert tl.ClaimSender({"bpm_tagger_url": "http://x"}, db).run_once()["retry"] == 0


def test_tagger_accounts_lists_bpm_taggers_accounts(env, monkeypatch):  # noqa: F811
    ops, client = env
    with _tagger({}) as srv:
        ops.config.update(bpm_tagger_url=srv.url, bpm_tagger_api_key="bpt_secret")
        r = client.get("/api/users/tagger-accounts", headers=H).json
        assert r["configured"] is True and r["accounts"][0]["username"] == "anabela"
    ops.config.update(bpm_tagger_url="http://127.0.0.1:9")
    r = client.get("/api/users/tagger-accounts", headers=H).json
    assert r["error"]["code"] == "unreachable" and r["accounts"] == []


@pytest.mark.parametrize("attempts,minutes", [(1, 2), (3, 8), (20, 360)])
def test_retry_delay_grows_then_caps(attempts, minutes):
    assert tl.retry_delay(attempts) == timedelta(minutes=minutes)


# ── set up in Settings ────────────────────────────────────────────────────────
def test_the_link_is_set_in_settings_masked_and_kept_0600(env, tmp_path, monkeypatch):  # noqa: F811
    import json
    import os
    ops, client = env
    ops.settings_path = str(tmp_path / "settings.json")
    monkeypatch.setenv("BPM_TAGGER_URL", "http://from-env:5000")
    monkeypatch.delenv("BPM_TAGGER_API_KEY", raising=False)
    with _tagger({}) as srv:
        r = client.post("/api/settings", headers=H, json={"bpm_tagger_url": srv.url, "bpm_tagger_api_key": "bpt_ui"})
        assert r.status_code == 200 and {"bpm_tagger_url", "bpm_tagger_api_key"} <= set(r.json["applied"])
        shown = client.get("/api/settings", headers=H).json["settings"]
        assert shown["bpm_tagger_api_key"] == "********" and shown["bpm_tagger_url"] == srv.url
        saved = json.load(open(ops.settings_path))
        assert saved["bpm_tagger_api_key"] == "bpt_ui"
        assert oct(os.stat(ops.settings_path).st_mode & 0o777) == "0o600"
        assert tl.configured(ops.config)
        assert client.get("/api/users/tagger-accounts", headers=H).json["accounts"][0]["username"] == "anabela"
        # The mask leaves the key alone; empty goes back to the environment.
        client.post("/api/settings", headers=H, json={"bpm_tagger_api_key": "********"})
        assert ops.config["bpm_tagger_api_key"] == "bpt_ui"
        client.post("/api/settings", headers=H, json={"bpm_tagger_url": "", "bpm_tagger_api_key": ""})
        assert ops.config["bpm_tagger_url"] == "http://from-env:5000" and ops.config["bpm_tagger_api_key"] == ""
        assert "bpm_tagger_api_key" not in json.load(open(ops.settings_path))
    bad = client.post("/api/settings", headers=H, json={"bpm_tagger_url": "ftp://x"})
    assert bad.status_code == 400


def test_the_settings_key_survives_a_restart(tmp_path, monkeypatch):
    from music_grabber import config as c
    monkeypatch.delenv("BPM_TAGGER_API_KEY", raising=False)
    cfg = {"db_path": str(tmp_path / "mg.db"), "bpm_tagger_api_key": ""}
    c.save_settings(c.settings_file_path(cfg["db_path"]), {"bpm_tagger_api_key": "bpt_ui"})
    assert c.load_settings_override(cfg)["bpm_tagger_api_key"] == "bpt_ui"
    assert "bpm_tagger_api_key" in c.SECRET_KEYS and "bpm_tagger_api_key" not in c.ENV_ONLY_KEYS


def test_test_button_checks_typed_values_without_saving(env):  # noqa: F811
    ops, client = env
    assert client.post("/api/settings/test-tagger", headers=H, json={}).status_code == 409
    with _tagger({}) as srv:
        r = client.post("/api/settings/test-tagger", headers=H, json={"bpm_tagger_url": srv.url, "bpm_tagger_api_key": "k"})
        assert r.json == {"ok": True, "message": "Connected: 1 account on BPM Tagger"}
        assert srv.calls("/api/v1/accounts")[0].headers["Authorization"] == "Bearer k"
    assert not tl.configured(ops.config)
    r = client.post("/api/settings/test-tagger", headers=H, json={"bpm_tagger_url": "http://127.0.0.1:9", "bpm_tagger_api_key": "k"})
    assert r.json["ok"] is False and "did not answer" in r.json["error"]
