"""Settings → Restart: a clean shutdown, then the process replaces itself (os.execv), so settings read only at
start (ANALYSIS=api's BPM Tagger address, workers) take effect without touching the container."""

import threading

from test_integration_api import H, env, _fake  # noqa: F401  (fixtures)

from music_grabber import main as mg_main


def test_restart_answers_then_asks_the_service(env, monkeypatch):  # noqa: F811
    ops, client = env
    assert client.post("/api/settings/restart", headers=H).status_code == 409     # not under `run`
    done = threading.Event()
    ops.svc.request_restart = done.set
    monkeypatch.setattr(ops, "RESTART_DELAY", 0.01)
    r = client.post("/api/settings/restart", headers=H)
    assert r.status_code == 200 and r.json == {"ok": True, "restarting": True}
    assert done.wait(2)


def test_only_admins_restart(env):  # noqa: F811
    ops, client = env
    ops.users_create("ana", "correct horse battery", "user")
    tok = ops.login("ana", "correct horse battery")["token"]
    assert client.post("/api/settings/restart", headers={"Authorization": f"Bearer {tok}"}).status_code == 403


def test_bpm_tagger_address_needs_a_restart_only_for_analysis_api(env, tmp_path):  # noqa: F811
    ops, client = env
    ops.settings_path = str(tmp_path / "settings.json")
    r = client.post("/api/settings", headers=H, json={"bpm_tagger_url": "http://bpm-tagger:5000"})
    assert r.json["restart_required"] == []
    ops.config["analysis"] = "api"
    r = client.post("/api/settings", headers=H, json={"bpm_tagger_url": "http://bpm-tagger:5001"})
    assert r.json["restart_required"] == ["bpm_tagger_url"]


class _StubService:
    def __init__(self):
        self.request_restart = None
        self.index = type("I", (), {"source": type("S", (), {"name": "filesystem"})()})()
        self.analysis = type("A", (), {"name": "none"})()
        self.hooks = type("Hk", (), {"names": [], "close": lambda self: None})()
        self.db = type("Db", (), {"close": lambda self: None})()
        self.pool = type("P", (), {"pipeline": type("Pl", (), {"providers": []})(), "join": lambda self, t: None})()
        self.client = type("C", (), {"status": lambda self: {"configured": False, "connected": True}})()
        self.mirror = None

    def seed_playlists(self):
        return 0

    def start_background(self):
        threading.Timer(0.01, self.request_restart).start()     # as if Settings → Restart were pressed

    def stop_background(self):
        pass


def test_run_shuts_down_then_replaces_itself(monkeypatch):
    svc = _StubService()
    calls = []
    monkeypatch.setattr(mg_main, "build_service", lambda cfg: svc)
    monkeypatch.setattr(mg_main, "_start_api", lambda cfg, s: None)
    monkeypatch.setattr(mg_main.signal, "signal", lambda *a: None)
    monkeypatch.setattr(mg_main.os, "execv", lambda exe, argv: calls.append(argv))
    assert mg_main.cmd_run({}) == 0
    assert calls and calls[0][1:] == ["-m", "music_grabber", "run"]
