"""Two-step sign-in (TOTP): turning it on, signing in with it, recovery codes, and the ways back in."""

import sqlite3
import threading
from types import SimpleNamespace

import pytest
from test_accounts import PW, H, bearer, parts, setup_admin  # noqa: F401  (parts: a fixture)

from music_grabber import totp
from music_grabber.api import AuthThrottle, create_app
from music_grabber.ops import OpsError


@pytest.fixture
def client(parts):  # noqa: F811
    return parts[0].test_client()


NOW = 1_800_000_010.0                  # a still clock: no test straddles two codes


@pytest.fixture(autouse=True)
def still(monkeypatch): monkeypatch.setattr(totp, "time", SimpleNamespace(time=lambda: NOW))


def step(): return int(NOW // 30)


def turn_on(client, t, name="paulo"):
    r = client.post("/api/me/2fa", json={"password": PW}, headers=bearer(t))
    assert r.status_code == 200, r.json
    secret = r.json["secret"]
    assert secret in r.json["uri"] and name in r.json["uri"]
    r = client.post("/api/me/2fa/confirm", json={"code": totp.code_at(secret, step() - 1)}, headers=bearer(t))
    assert r.status_code == 200, r.json
    return secret, r.json["recovery_codes"]


def sign_in(client, code=None, name="paulo", pw=PW):
    return client.post("/api/auth/login", json={"username": name, "password": pw, **({"code": code} if code is not None else {})})


def test_the_password_alone_no_longer_signs_in(client):
    t = setup_admin(client)
    assert client.get("/api/me", headers=bearer(t)).json["user"]["two_factor"] == {"on": False, "recovery_left": 0}
    secret, codes = turn_on(client, t)
    assert client.get("/api/me", headers=bearer(t)).json["user"]["two_factor"] == {"on": True, "recovery_left": 10}
    r = sign_in(client)
    assert (r.status_code, r.json["error"]) == (401, "code_needed") and "token" not in r.json
    r = sign_in(client, "000000" if totp.matching_step(secret, "000000") is None else "111111")
    assert (r.status_code, r.json["error"]) == (401, "bad_code") and "token" not in r.json
    good = totp.code_at(secret, step())
    r = sign_in(client, f"{good[:3]} {good[3:]}")
    assert r.status_code == 200 and client.get("/api/me", headers=bearer(r.json["token"])).status_code == 200
    assert sign_in(client, good).json["error"] == "bad_code"                    # a code works once


def test_a_wrong_password_says_nothing_about_the_second_step(client):
    secret, _ = turn_on(client, setup_admin(client))
    for code in (None, totp.code_at(secret, step())):
        assert sign_in(client, code, pw="wrong password").json["error"] == "bad_credentials"
    assert sign_in(client, totp.code_at(secret, step())).status_code == 200     # and it did not use the code up


def test_nothing_changes_until_a_code_confirms_it(client):
    t = setup_admin(client)
    assert client.post("/api/me/2fa/confirm", json={"code": "123456"}, headers=bearer(t)).json["error"] == "not_started"
    assert client.post("/api/me/2fa", json={"password": "nope"}, headers=bearer(t)).status_code == 403
    client.post("/api/me/2fa", json={"password": PW}, headers=bearer(t))
    r = client.post("/api/me/2fa/confirm", json={"code": "12345"}, headers=bearer(t))
    assert (r.status_code, r.json["error"]) == (403, "bad_code")                 # 403: a 401 would sign the page out
    assert sign_in(client).status_code == 200                                    # still the password alone
    turn_on(client, t)
    r = client.post("/api/me/2fa", json={"password": PW}, headers=bearer(t))     # and the key is never shown again
    assert (r.status_code, r.json["error"]) == (409, "already_on") and "secret" not in r.json


def test_turning_it_on_signs_the_other_devices_out(client):
    setup_admin(client)
    here, there = sign_in(client).json["token"], sign_in(client).json["token"]
    turn_on(client, here)
    assert client.get("/api/me", headers=bearer(here)).status_code == 200
    assert client.get("/api/me", headers=bearer(there)).status_code == 401


def test_recovery_codes_work_once_and_can_be_made_again(client):
    t = setup_admin(client)
    secret, codes = turn_on(client, t)
    assert sign_in(client, codes[3].upper().replace("-", " ")).status_code == 200
    assert sign_in(client, codes[3]).json["error"] == "bad_code"
    assert client.get("/api/me", headers=bearer(t)).json["user"]["two_factor"]["recovery_left"] == 9
    ask = {"password": PW, "code": totp.code_at(secret, step())}
    assert client.post("/api/me/2fa/recovery", json={**ask, "password": "x"}, headers=bearer(t)).status_code == 403
    new = client.post("/api/me/2fa/recovery", json=ask, headers=bearer(t)).json["recovery_codes"]
    assert len(new) == 10 and not set(new) & set(codes)
    assert sign_in(client, codes[0]).json["error"] == "bad_code" and sign_in(client, new[0]).status_code == 200


def test_turning_it_off_needs_the_password_and_a_code(client):
    t = setup_admin(client)
    secret, codes = turn_on(client, t)
    for body, error in (({"password": PW}, "bad_code"), ({"password": PW, "code": "12"}, "bad_code"),
                        ({"password": "x", "code": codes[0]}, "bad_credentials")):
        r = client.post("/api/me/2fa/off", json=body, headers=bearer(t))
        assert (r.status_code, r.json["error"]) == (403, error)
    assert client.post("/api/me/2fa/off", json={"password": PW, "code": codes[0]}, headers=bearer(t)).status_code == 200
    assert sign_in(client).status_code == 200
    assert client.post("/api/me/2fa/off", json={"password": PW, "code": codes[1]}, headers=bearer(t)).json["error"] == "not_on"


def test_two_sign_ins_at_once_cannot_share_a_code(parts):  # noqa: F811
    app, ops = parts
    secret, codes = turn_on(app.test_client(), setup_admin(app.test_client()))
    for code in (totp.code_at(secret, step()), codes[0]):
        won, start = [], threading.Barrier(6)

        def go():
            start.wait()
            try:
                won.append(ops.login("paulo", PW, code))
            except OpsError as e:
                assert e.code == "bad_code"
        ts = [threading.Thread(target=go) for _ in range(6)]
        [x.start() for x in ts]
        [x.join() for x in ts]
        assert len(won) == 1


def test_wrong_codes_lock_the_account_s_second_step_from_any_address(parts):  # noqa: F811
    _, ops = parts
    clock = [1000.0]
    client = create_app(ops, "t" * 20, throttle=AuthThrottle(clock=lambda: clock[0])).test_client()
    ops.create_first_admin("paulo", PW)
    ops.users_create("bobby", PW)
    t = sign_in(client).json["token"]
    secret, codes = turn_on(client, t)
    addr = iter(range(1, 200))

    def from_elsewhere(code, name="paulo"):
        return client.post("/api/auth/login", json={"username": name, "password": PW, "code": code}, environ_base={"REMOTE_ADDR": f"10.0.0.{next(addr)}"})
    assert [from_elsewhere("1").status_code for _ in range(10)] == [401] * 10
    assert from_elsewhere(codes[0]).status_code == 429 and from_elsewhere(codes[0], "PAULO").status_code == 429
    assert from_elsewhere("", "bobby").status_code == 200                        # nobody else
    assert client.get("/api/me", headers=bearer(t)).status_code == 200           # nor who is signed in
    clock[0] += 61
    assert from_elsewhere(codes[0]).status_code == 429                           # longer than a wrong password's minute
    clock[0] += 900
    assert from_elsewhere(codes[0]).status_code == 200


def test_an_administrator_can_turn_it_off(client, parts):  # noqa: F811
    ops = parts[1]
    admin = setup_admin(client)
    uid = ops.users_create("bobby", PW)["user"]["id"]
    bob = sign_in(client, name="bobby").json["token"]
    secret, _ = turn_on(client, bob, "bobby")
    listed = {u["username"]: u["two_factor"] for u in client.get("/api/users", headers=bearer(admin)).json["users"]}
    assert listed == {"bobby": {"on": True}, "paulo": {"on": False}}
    assert client.patch(f"/api/users/{uid}", json={"two_factor": False}, headers=bearer(bob)).status_code == 403
    assert client.patch(f"/api/users/{uid}", json={"two_factor": True}, headers=bearer(admin)).status_code == 400
    assert client.patch(f"/api/users/{uid}", json={"two_factor": False}, headers=bearer(admin)).status_code == 200
    assert sign_in(client, name="bobby").status_code == 200


def test_the_secret_stays_on_the_server(client, parts, caplog):  # noqa: F811
    ops = parts[1]
    t = setup_admin(client)
    with caplog.at_level("DEBUG"):
        secret, codes = turn_on(client, t)
        login = sign_in(client, codes[0])
    pages = login.get_data(as_text=True) + "".join(client.get(p, headers=bearer(t)).get_data(as_text=True) for p in ("/api/me", "/api/users", "/api/status"))
    assert secret not in pages + caplog.text and "last_step" not in pages
    with sqlite3.connect(ops.db.db_path) as conn:
        stored = str(conn.execute("SELECT recovery FROM user_totp").fetchall())
    assert not any(c in stored or c.replace("-", "") in stored for c in codes)   # only their hashes
    uid = ops.users_create("second", PW, "admin")["user"]["id"]
    ops.users_delete(client.get("/api/me", headers=bearer(t)).json["user"]["id"])
    with sqlite3.connect(ops.db.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM user_totp").fetchone()[0] == 0 and uid


def test_the_api_token_has_no_second_step_of_its_own(client):
    setup_admin(client)
    assert client.post("/api/me/2fa", json={"password": PW}, headers=H).json["error"] == "no_account"
