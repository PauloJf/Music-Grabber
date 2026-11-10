"""ecosystem/: the single-origin bundle. Static checks only (no Docker here): the compose file,
the gateway config and the env example must agree with each other and with the code."""

import re
from pathlib import Path

import yaml
from test_docs import KNOWN, SECRETISH, _host_of

ROOT = Path(__file__).resolve().parent.parent
ECO = ROOT / "ecosystem"
COMPOSE = yaml.safe_load((ECO / "docker-compose.yml").read_text(encoding="utf-8"))
SERVICES = COMPOSE["services"]
CADDY = (ECO / "Caddyfile").read_text(encoding="utf-8")
ENV_EXAMPLE = (ECO / ".env.example").read_text(encoding="utf-8")


def test_only_the_gateway_publishes_a_port_and_on_loopback_by_default():
    assert COMPOSE["name"] == "music"
    for name, svc in SERVICES.items():
        if name != "gateway":
            assert "ports" not in svc, f"{name} must be reachable through the gateway only"
    assert SERVICES["gateway"]["ports"] == ["${GATEWAY_BIND:-127.0.0.1}:${GATEWAY_PORT:-8080}:8080"]


def test_the_gateway_routes_match_the_services():
    assert ":8080 {" in CADDY
    assert re.search(r"handle_path /grabber/\* \{\s*reverse_proxy music-grabber:8099", CADDY)   # prefix stripped
    assert re.search(r"handle \{\s*reverse_proxy bpm-tagger:5000", CADDY)
    assert "redir /grabber /grabber/" in CADDY
    assert SERVICES["music-grabber"]["environment"]["UI_BASE_PATH"] == "/grabber"
    assert "auto_https off" in CADDY and "admin off" in CADDY


def test_music_grabber_only_gets_variables_the_code_reads():
    unknown = sorted(set(SERVICES["music-grabber"]["environment"]) - KNOWN)
    assert not unknown, unknown


def test_no_literal_secrets_and_every_variable_is_in_the_env_example():
    used = set()
    for name, svc in SERVICES.items():
        for k, v in (svc.get("environment") or {}).items():
            used |= set(re.findall(r"\$\{([A-Z0-9_]+)", str(v)))
            if SECRETISH.search(k):
                assert str(v).startswith("${"), f"{name}.{k} has a literal value"
        for v in list(svc.get("ports") or []) + list(svc.get("volumes") or []):
            used |= set(re.findall(r"\$\{([A-Z0-9_]+)", str(v)))
    documented = set(re.findall(r"^#? ?([A-Z][A-Z0-9_]+)=", ENV_EXAMPLE, re.M))
    assert used <= documented, f"not in ecosystem/.env.example: {sorted(used - documented)}"
    assert documented <= used, f"ecosystem/.env.example names unused variables: {sorted(documented - used)}"
    for line in ENV_EXAMPLE.splitlines():                       # the example itself holds no secret values
        m = re.match(r"^#? ?([A-Z][A-Z0-9_]+)=(\S*)", line)
        if m and SECRETISH.search(m.group(1)):
            assert m.group(2) == "", f"{m.group(1)} has a value in the example"


def test_both_apps_share_one_music_folder_and_grabber_files_into_the_watched_intake():
    grabber, tagger = SERVICES["music-grabber"], SERVICES["bpm-tagger"]
    g, t = _host_of(grabber["volumes"], "/music"), _host_of(tagger["volumes"], "/music")
    assert g and g == t
    env = grabber["environment"]
    assert env["ANALYSIS"] == "intake" and env["INTAKE_DIR"].startswith(env["MUSIC_DIR"].rstrip("/") + "/")
    assert tagger["environment"]["MODE"] == "watch"
    assert "navidrome" not in str(env.get("POST_IMPORT_HOOKS", ""))       # BPM Tagger rescans after tagging
    assert tagger["environment"]["MUSIC_GRABBER_URL"] == "http://music-grabber:8099"


def test_every_app_has_a_health_check_and_the_gateway_waits_for_them():
    for name in ("gateway", "bpm-tagger", "music-grabber"):
        assert "healthz" in " ".join(SERVICES[name]["healthcheck"]["test"]), name
    assert SERVICES["gateway"]["depends_on"] == {"bpm-tagger": {"condition": "service_healthy"},
                                                 "music-grabber": {"condition": "service_healthy"}}


def test_navidrome_is_optional():
    assert SERVICES["navidrome"]["profiles"] == ["navidrome"]
    assert "navidrome" not in SERVICES["gateway"]["depends_on"]


def test_the_image_has_a_health_check_and_the_stable_tagger_image_is_used():
    assert "HEALTHCHECK" in (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert SERVICES["bpm-tagger"]["image"] == "gatoserio/bpm-tagger:latest"
