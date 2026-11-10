"""Single sign-on from BPM Tagger: the identity-token contract, the exchange route, how a token's
person becomes an account here, the non-sliding hour-long session, and the secret staying secret."""

import hashlib
import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from contract_schema import digest
from test_api import TOKEN
from test_ops import FakeClient

from music_grabber import accounts
from music_grabber import config as cfgmod
from music_grabber import ecosystem_token as et
from music_grabber.api import AuthThrottle, create_app
from music_grabber.db import Database
from music_grabber.db import users as users_db
from music_grabber.ops import NO_PASSWORD, Ops
from music_grabber.sync_engine import GrabberService

ROOT = Path(__file__).resolve().parent.parent
CONTRACT = ROOT / "ecosystem" / "contracts" / "identity-token-v1.json"
VECTORS = json.loads(CONTRACT.read_text(encoding="utf-8"))["vectors"]
SECRET = "s3cret-shared-by-both-apps-" + "x" * 16
PW = "correct horse battery"
H = {"Authorization": f"Bearer {TOKEN}"}


def bearer(t): return {"Authorization": f"Bearer {t}"}


def make(tmp_path, secret=SECRET, admin_name="", throttle=None):
    cfg = {"db_path": str(tmp_path / "mg.db"), "music_dir": str(tmp_path / "music"),
           "provider_order": "ytdlp", "output_format": "mp3-128", "auto_accept_threshold": 0.85,
           "ask_threshold": 0.55, "path_template": "{AlbumArtist}/{Album}/{TrackNo:02d} - {Title}.{ext}",
           "ecosystem_secret": secret, "sso_admin_username": admin_name}
    svc = GrabberService(cfg, Database(cfg["db_path"]))
    svc.client = FakeClient()
    svc.sync.client = svc.client
    svc.pool.pipeline.providers = []
    ops = Ops(svc, cfg)
    return create_app(ops, TOKEN, throttle=throttle).test_client(), ops


@pytest.fixture
def mg(tmp_path):
    return make(tmp_path)


def tok(sub="player:7", username="ana", role="member", aud="music-grabber", secret=SECRET, **kw):
    return et.mint(secret, iss="bpm-tagger", aud=aud, sub=sub, username=username, role=role, **kw)


def sso(client, token):
    return client.post("/api/auth/sso", json={"token": token})


def add_local(ops, name, role="user"):
    return ops.users_create(name, PW, role)["user"]


# ── the contract ──────────────────────────────────────────────────────────────
def test_the_token_module_and_the_contract_are_the_pinned_versions():
    raw = (ROOT / "music_grabber" / "ecosystem_token.py").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == "1209d8fbd77e357932567f63756d38678215e269fc276c7e6b0efe3dd0cc4182"
    assert digest(CONTRACT) == "d77f2a805b0fd161f495cf7a24f12171c79dbad5363a9a3d39b86ded7ea75ab3"


@pytest.mark.parametrize("vec", VECTORS["valid"], ids=lambda v: v["payload"]["sub"])
def test_valid_vectors_verify_to_their_payload(vec):
    p = vec["payload"]
    assert et.verify(VECTORS["secret"], vec["token"], aud=p["aud"], now=p["iat"] + 1) == p
    with pytest.raises(et.TokenError):                                  # and only for their audience
        et.verify(VECTORS["secret"], vec["token"], aud="someone-else", now=p["iat"] + 1)


@pytest.mark.parametrize("vec", VECTORS["invalid"], ids=lambda v: v["why"])
def test_invalid_vectors_are_refused(vec):
    now = VECTORS["valid"][0]["payload"]["iat"] + 1
    with pytest.raises(et.TokenError):
        et.verify(VECTORS["secret"], vec["token"], aud="music-grabber", now=now)


# ── on/off ────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("secret", ["", "too-short-to-be-safe"])
def test_without_a_usable_secret_the_feature_is_absent(tmp_path, secret, caplog):
    with caplog.at_level(logging.WARNING):
        c, _ = make(tmp_path, secret=secret)
    assert c.get("/api/auth/state").json == {"needs_setup": True, "sso": False}
    r = sso(c, tok())
    assert r.status_code == 404 and r.json["error"] == "not_found"
    warned = [r for r in caplog.records if "ECOSYSTEM_SECRET" in r.getMessage()]
    assert len(warned) == (1 if secret else 0)
    assert not secret or secret not in caplog.text


def test_state_says_sso_when_the_secret_is_usable(mg):
    assert mg[0].get("/api/auth/state").json["sso"] is True


# ── the exchange ──────────────────────────────────────────────────────────────
def test_exchange_gives_a_working_session_like_a_login(mg):
    c, ops = mg
    add_local(ops, "paulo", "admin")
    r = sso(c, tok())
    assert r.status_code == 200 and set(r.json) == {"token", "user"}
    me = c.get("/api/me", headers=bearer(r.json["token"])).json
    assert me["user"]["username"] == "ana" and me["user"]["role"] == "user" and me["via"] == "session"
    assert c.get("/api/settings", headers=bearer(r.json["token"])).status_code == 403       # a user, not an admin
    login = c.post("/api/auth/login", json={"username": "paulo", "password": PW}).json
    assert set(login) == set(r.json) and set(login["user"]) == set(r.json["user"])


def test_admin_token_becomes_an_admin_session(mg):
    c, ops = mg
    r = sso(c, tok(sub="admin", username="admin", role="admin"))
    t = r.json["token"]
    assert c.get("/api/me", headers=bearer(t)).json["user"]["role"] == "admin"
    assert c.get("/api/settings", headers=bearer(t)).status_code == 200


def test_a_token_works_once(mg):
    c, _ = mg
    t = tok()
    assert sso(c, t).status_code == 200
    r = sso(c, t)
    assert r.status_code == 401 and r.json["error"] == "invalid_token"


def test_service_tokens_are_refused(mg):
    r = sso(mg[0], tok(sub="service:x", username="x", role="service"))
    assert r.status_code == 403 and r.json["error"] == "sso_forbidden"
    assert mg[1].db.count_users() == 0


@pytest.mark.parametrize("bad", [
    lambda: tok(aud="bpm-tagger"),
    lambda: tok(now=datetime.now(timezone.utc).timestamp() - 600),
    lambda: tok()[:-4] + "AAAA",
    lambda: tok(secret="another-secret-also-long-enough-0123"),
    lambda: "not-a-token",
    lambda: "",
], ids=["wrong_audience", "expired", "tampered", "other_secret", "garbage", "empty"])
def test_bad_tokens_are_401_and_never_echoed(mg, bad, caplog):
    t = bad()
    with caplog.at_level(logging.DEBUG):
        r = sso(mg[0], t)
    assert r.status_code == 401 and r.json["error"] == "invalid_token"
    assert not t or (t not in r.get_data(as_text=True) and t not in caplog.text)


def test_bad_tokens_feed_the_lockout(tmp_path):
    now = [0.0]
    c, _ = make(tmp_path, throttle=AuthThrottle(3, 60, clock=lambda: now[0]))
    for t in (tok(aud="bpm-tagger"), tok(now=1.0), tok()[:-4] + "AAAA"):
        assert sso(c, t).status_code == 401
    r = sso(c, tok())                                   # even a good one, while locked out
    assert r.status_code == 429 and "Retry-After" in r.headers
    assert c.post("/api/auth/login", json={"username": "x", "password": "y"}).status_code == 429
    now[0] = 61.0
    assert sso(c, tok()).status_code == 200


# ── who the token becomes ─────────────────────────────────────────────────────
def test_links_an_existing_local_user_by_name_keeping_everything(mg):
    c, ops = mg
    add_local(ops, "paulo", "admin")
    ana = add_local(ops, "Ana", "user")
    with sqlite3.connect(ops.db.db_path) as conn:
        conn.execute("INSERT INTO artist_prefs (user_id, dz_artist_id, name, follow) VALUES (?, '27', 'Daft Punk', 1)", (ana["id"],))
        conn.execute("INSERT INTO item_dismissals (user_id, kind, ref) VALUES (?, 'release', '99')", (ana["id"],))
    r = sso(c, tok(username="ana"))                     # a member over there, case differs
    me = c.get("/api/me", headers=bearer(r.json["token"])).json["user"]
    assert me["id"] == ana["id"] and me["username"] == "Ana" and me["role"] == "user"       # role kept
    with sqlite3.connect(ops.db.db_path) as conn:
        assert conn.execute("SELECT user_id, follow FROM artist_prefs").fetchall() == [(ana["id"], 1)]
        assert conn.execute("SELECT user_id FROM item_dismissals").fetchall() == [(ana["id"],)]
    assert ops.db.get_user(ana["id"])["external_sub"] == "player:7" and not ops.db.get_user(ana["id"])["sso_managed"]
    # the local password keeps working, and the role is never changed by later sign-ins
    assert c.post("/api/auth/login", json={"username": "ana", "password": PW}).status_code == 200
    ops.db.set_user_role(ana["id"], "admin")            # promoted locally later: sign-on leaves it alone
    sso(c, tok(username="ana"))
    assert ops.db.get_user(ana["id"])["role"] == "admin"


def test_the_same_sub_finds_the_same_user_after_a_rename_over_there(mg):
    c, ops = mg
    first = sso(c, tok(username="ana")).json["user"]
    add_local(ops, "anna")                              # a local user with the new name must not be taken over
    again = sso(c, tok(username="anna")).json["user"]
    assert again["id"] == first["id"] and again["username"] == "ana"
    assert ops.db.count_users() == 2


def test_a_name_taken_by_someone_linked_elsewhere_gets_a_distinct_account(mg):
    c, ops = mg
    a = sso(c, tok(sub="player:7", username="ana")).json["user"]
    b = sso(c, tok(sub="player:8", username="ANA")).json["user"]
    assert a["id"] != b["id"] and b["username"] == "ANA-2"
    c3 = sso(c, tok(sub="player:9", username="ana")).json["user"]
    assert c3["username"] == "ana-3"


@pytest.mark.parametrize("wanted,expect", [("jo", "jo-user"), ("Zoë Smith", "ZoSmith"), ("ç", "user"),
                                           ("_x_y", "x_y"), ("a" * 40, "a" * 32)])
def test_invalid_names_are_made_valid(mg, wanted, expect):
    u = sso(mg[0], tok(username=wanted)).json["user"]
    assert u["username"] == expect and accounts.check_username(u["username"]) is None


def test_admin_links_to_the_first_admin(mg):
    c, ops = mg
    add_local(ops, "zed")
    first = add_local(ops, "paulo", "admin")
    add_local(ops, "second", "admin")
    u = sso(c, tok(sub="admin", username="admin", role="admin")).json["user"]
    assert u["id"] == first["id"] and ops.db.count_users() == 3


def test_admin_links_to_the_configured_username(tmp_path):
    c, ops = make(tmp_path, admin_name="Boss")
    add_local(ops, "paulo", "admin")
    boss = add_local(ops, "boss", "admin")
    assert sso(c, tok(sub="admin", username="admin", role="admin")).json["user"]["id"] == boss["id"]


def test_admin_with_no_admin_yet_creates_one(tmp_path):
    c, ops = make(tmp_path, admin_name="chief")
    u = sso(c, tok(sub="admin", username="admin", role="admin")).json["user"]
    assert u["username"] == "chief" and u["role"] == "admin"
    assert c.get("/api/auth/state").json["needs_setup"] is False
    c2, _ = make(tmp_path / "other")
    assert sso(c2, tok(sub="admin", username="admin", role="admin")).json["user"]["username"] == "admin"


def test_sso_managed_roles_follow_the_token_both_ways(mg):
    c, ops = mg
    u = sso(c, tok(sub="player:3", username="kim", role="member")).json["user"]
    assert u["role"] == "user"
    assert sso(c, tok(sub="player:3", username="kim", role="admin")).json["user"]["role"] == "admin"
    assert sso(c, tok(sub="player:3", username="kim", role="member")).json["user"]["role"] == "user"
    assert ops.db.get_user(u["id"])["sso_managed"] == 1


def test_an_sso_created_account_has_no_password(mg):
    c, ops = mg
    sso(c, tok(username="ana"))
    assert ops.db.get_user_credentials("ana")["password_hash"] == NO_PASSWORD
    assert accounts.verify_password(PW, NO_PASSWORD) is False and accounts.verify_password("", NO_PASSWORD) is False
    for pw in (PW, "", NO_PASSWORD):
        r = c.post("/api/auth/login", json={"username": "ana", "password": pw})
        assert r.status_code == 401 and r.json["error"] == "bad_credentials"


# ── the session ───────────────────────────────────────────────────────────────
def test_sso_session_lasts_an_hour_and_never_slides(mg, monkeypatch):
    c, ops = mg
    t0 = datetime.now(timezone.utc)
    clock = [t0]
    monkeypatch.setattr(users_db, "_now", lambda: clock[0])
    t = sso(c, tok()).json["token"]
    add_local(ops, "local")
    lt = c.post("/api/auth/login", json={"username": "local", "password": PW}).json["token"]
    with sqlite3.connect(ops.db.db_path) as conn:           # long unseen: a password session would slide now
        conn.execute("UPDATE sessions SET last_seen=?", ((t0 - timedelta(hours=2)).isoformat(),))
    for minutes in (30, 59):
        clock[0] = t0 + timedelta(minutes=minutes)
        assert c.get("/api/me", headers=bearer(t)).status_code == 200
        assert c.get("/api/me", headers=bearer(lt)).status_code == 200
    clock[0] = t0 + timedelta(minutes=61)
    assert c.get("/api/me", headers=bearer(t)).status_code == 401
    assert c.get("/api/me", headers=bearer(lt)).status_code == 200                       # a password session slides on
    with sqlite3.connect(ops.db.db_path) as conn:
        rows = dict(conn.execute("SELECT sso, expires_at FROM sessions").fetchall())
    assert datetime.fromisoformat(rows[1]) == t0 + timedelta(hours=1)                     # never moved
    assert datetime.fromisoformat(rows[None]) == t0 + timedelta(minutes=30, days=14)       # this one slid


# ── the secret stays secret ───────────────────────────────────────────────────
def test_the_secret_is_never_shown_saved_or_logged(mg, tmp_path, caplog):
    c, ops = mg
    with caplog.at_level(logging.DEBUG):
        t = sso(c, tok(sub="admin", username="admin", role="admin")).json["token"]
        sso(c, tok(aud="nope"))
        outputs = [c.get(p, headers=h).get_data(as_text=True)
                   for p in ("/api/settings", "/api/status", "/api/auth/state", "/api/me") for h in (H, bearer(t))]
    assert all(SECRET not in o for o in outputs)
    assert SECRET not in caplog.text
    assert cfgmod.masked(ops.config)["ecosystem_secret"] == "********"
    path = str(tmp_path / "settings.json")
    cfgmod.save_settings(path, {"ecosystem_secret": SECRET, "output_format": "flac"})
    assert SECRET not in Path(path).read_text(encoding="utf-8")
    cfg = {"db_path": str(tmp_path / "mg.db"), "ecosystem_secret": "from-env"}
    Path(path).write_text(json.dumps({"ecosystem_secret": "from-file"}), encoding="utf-8")
    assert cfgmod.load_settings_override(cfg)["ecosystem_secret"] == "from-env"


def test_config_reads_the_env(monkeypatch):
    monkeypatch.setenv("ECOSYSTEM_SECRET", SECRET)
    monkeypatch.setenv("SSO_ADMIN_USERNAME", " chief ")
    cfg = cfgmod.build_config()
    assert cfg["ecosystem_secret"] == SECRET and cfg["sso_admin_username"] == "chief"


# ── migration ─────────────────────────────────────────────────────────────────
OLD_DDL = """
CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE COLLATE NOCASE,
  password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'user', prefs TEXT NOT NULL DEFAULT '{}',
  created_at TEXT, last_login TEXT);
CREATE TABLE sessions (token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, created_at TEXT,
  expires_at TEXT NOT NULL, last_seen TEXT, FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE);
"""


def test_a_database_from_before_sso_migrates_and_keeps_its_rows(tmp_path):
    path = tmp_path / "old.db"
    now = datetime.now(timezone.utc)
    with sqlite3.connect(path) as conn:
        conn.executescript(OLD_DDL)
        conn.execute("INSERT INTO users (username, password_hash, role) VALUES ('paulo', ?, 'admin')",
                     (accounts.hash_password(PW),))
        conn.execute("INSERT INTO sessions VALUES (?, 1, ?, ?, ?)", (users_db.token_hash("old-session-token"),
                     now.isoformat(), (now + timedelta(days=14)).isoformat(), now.isoformat()))
    db = Database(str(path))
    assert list(tmp_path.glob("old.db.bak-*")), "a backup is written before the schema changes"
    with sqlite3.connect(path) as conn:
        ucols = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
        scols = {r[1] for r in conn.execute("PRAGMA table_info(sessions)")}
        indexes = {r[1] for r in conn.execute("PRAGMA index_list(users)")}
    assert {"external_sub", "sso_managed"} <= ucols and "sso" in scols and "idx_users_external_sub" in indexes
    u = db.session_user("old-session-token", 14)
    assert u["username"] == "paulo" and u["role"] == "admin" and u["external_sub"] is None
    db.set_user_external_sub(u["id"], "admin")
    assert db.get_user_by_external_sub("admin")["id"] == u["id"]
    with pytest.raises(ValueError):                     # one account per sub
        db.create_user("other", NO_PASSWORD, "user", external_sub="admin")
    Database(str(path))                                 # reopening is a no-op


def test_a_member_never_links_by_name_into_a_local_administrator(mg):
    c, ops = mg
    boss = add_local(ops, "ana", "admin")
    u = sso(c, tok(sub="player:7", username="Ana", role="member")).json["user"]
    assert u["id"] != boss["id"] and u["role"] == "user" and u["username"] != "ana"
    assert ops.db.get_user(boss["id"]).get("external_sub") is None        # the administrator is untouched
