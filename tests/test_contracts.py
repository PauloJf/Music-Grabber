"""The contracts in ecosystem/contracts are what companion apps code against. This side must
answer in those shapes, and the file must not change without the other repo's copy changing too."""

from pathlib import Path

import contract_schema as cs
import pytest
from test_integration_api import _fake, env, make_key  # noqa: F401  (fixtures)

CONTRACTS = Path(__file__).resolve().parent.parent / "ecosystem" / "contracts"
REQUESTS = CONTRACTS / "requests-v1.json"
# Pinned: BPM Tagger keeps the same file (docs/contracts/requests-v1.json) under the same digest.
# Changing the contract means changing both repos, additively, and both pins.
REQUESTS_DIGEST = "2c4a41c73fb3be90352643cb08474b812d332b359cd8b36db487f3ebe1e1f3aa"


@pytest.fixture(scope="module")
def contract():
    return cs.load(REQUESTS)


def test_the_contract_file_is_the_pinned_one():
    assert cs.digest(REQUESTS) == REQUESTS_DIGEST


def test_the_examples_in_the_contract_conform_to_it(contract):
    for name, examples in contract["examples"].items():
        assert examples, name
        for example in examples:
            cs.check(example, name, contract)


def test_the_checker_rejects_what_the_contract_forbids(contract):
    assert cs.errors({"ok": True, "result": "maybe"}, {"$ref": "RequestAnswer"}, contract)
    assert cs.errors({"id": 1, "status": "done", "needs_choice": False}, {"$ref": "RequestView"}, contract)   # no path
    assert cs.errors({"title": "x", "artist": "y", "shell": "rm"}, {"$ref": "RequestBody"}, contract)
    assert cs.errors({"id": "1", "status": "done", "needs_choice": False, "path": None}, {"$ref": "RequestView"}, contract)


def test_request_answers_and_views_match_the_contract(env, contract):  # noqa: F811
    _, client = env
    _, kh = make_key(client)
    for body in contract["examples"]["RequestBody"]:
        r = client.post("/api/v1/requests", json=body, headers=kh)
        assert r.status_code in (200, 201), r.json
        cs.check(r.json, "RequestAnswer", contract)
    first = client.post("/api/v1/requests", json=contract["examples"]["RequestBody"][0], headers=kh).json
    cs.check(first, "RequestAnswer", contract)
    assert first["result"] == "already_requested"

    one = client.get(f"/api/v1/requests/{first['id']}", headers=kh)
    assert one.status_code == 200
    cs.check(one.json, "RequestView", contract)
    many = client.get(f"/api/v1/requests?ids={first['id']},99999", headers=kh)
    cs.check(many.json, "RequestList", contract)
    assert [x["id"] for x in many.json["requests"]] == [first["id"]]


def test_errors_match_the_contract(env, contract):  # noqa: F811
    _, client = env
    _, kh = make_key(client)
    for r in (client.get("/api/v1/requests", headers=kh),                      # the probe BPM Tagger uses
              client.post("/api/v1/requests", json={}, headers=kh),
              client.get("/api/v1/requests/99999", headers=kh)):
        assert r.status_code >= 400
        cs.check(r.json, "Error", contract)
    assert client.get("/api/v1/requests", headers=kh).json["error"] == "no_ids"


def test_every_queue_state_is_in_the_contract(contract):
    from music_grabber.db import constants
    states = {v for k, v in vars(constants).items() if k.isupper() and isinstance(v, str)}
    states |= {s for k, v in vars(constants).items() if k.isupper() and isinstance(v, (tuple, list, set, frozenset))
               for s in v if isinstance(s, str)}
    allowed = set(contract["definitions"]["RequestView"]["properties"]["status"]["enum"])
    assert {"pending", "done", "failed"} <= states
    assert states <= allowed, f"queue states missing from the contract: {sorted(states - allowed)}"
