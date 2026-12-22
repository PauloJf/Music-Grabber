# ruff: noqa: F811
"""Queue actions that must do what they say: cancel stops a download, "first" is first, another version can be chosen."""

import pytest
from test_api import H, TOKEN
from test_ops import ops  # noqa: F401  (fixture)

from music_grabber.api import create_app
from music_grabber.ops import OpsError
from music_grabber.providers.base import ProviderCandidate


class Prov:
    name = "deezer"

    def __init__(self, during): self.during, self.tries = during, 0

    def search(self, meta, limit=8):
        return [ProviderCandidate(provider="deezer", provider_track_id="1", title="T", artist="A", album="", duration_ms=1000,
                                  isrc="", quality="", url="", cover_url="")]

    def download(self, c, tmp, progress_cb=None):
        self.tries += 1
        self.during()
        try:
            progress_cb(0.5)
        except Exception as exc:
            raise RuntimeError("wrapped by the provider") from exc
        raise AssertionError("went on downloading")


def test_cancelling_a_running_download_stops_it_and_it_stays_cancelled(ops):
    i = ops.queue_add({"title": "T", "artist": "A", "duration_ms": 1000})["id"]
    pipe = ops.svc.pool.pipeline
    refused = []

    def cancel():
        ops.queue_cancel(i)
        with pytest.raises(OpsError) as e:
            ops.queue_retry(i)                      # the worker is still on it
        refused.append(e.value.code)
    prov = Prov(cancel)
    pipe.providers = [prov]
    pipe.auto_accept = 0.1
    assert pipe.process_item(ops.db.claim_next_grab()) == "skipped"
    item = ops.queue_item(i)["item"]
    assert (item["status"], item["error"], prov.tries, refused) == ("skipped", None, 1, ["still_stopping"])
    assert ops.queue_retry(i)["ok"]


def test_front_goes_ahead_of_everything(ops):
    ids = [ops.queue_add({"title": f"S{k}", "artist": "A"})["id"] for k in range(3)]
    ops.queue_priority(ids[1], 5)
    ops.queue_priority(ids[2], "front")
    assert ops.db.claim_next_grab()["id"] == ids[2]


def test_cancel_waiting_leaves_running_and_finished_alone(ops):
    ids = [ops.queue_add({"title": f"S{k}", "artist": "A"})["id"] for k in range(3)]
    ops.db.transition(ids[0], "downloading")
    client = create_app(ops, TOKEN).test_client()
    assert client.post("/api/queue/cancel-waiting", headers=H).json["cancelled"] == 2
    assert [ops.queue_item(i)["item"]["status"] for i in ids] == ["downloading", "skipped", "skipped"]


def test_another_version_goes_through_the_inbox_and_leaving_keeps_the_file(ops, tmp_path):
    i = ops.queue_add({"title": "T", "artist": "A"})["id"]
    with pytest.raises(OpsError) as e:
        ops.queue_rematch(i)                         # still waiting
    assert e.value.code == "not_rematchable"
    f = tmp_path / "t.mp3"
    f.write_bytes(b"x")
    ops.db.update_grab(i, final_path=str(f))
    ops.db.transition(i, "done")
    client = create_app(ops, TOKEN).test_client()
    assert client.post(f"/api/queue/{i}/rematch", headers=H).json["ok"]
    assert [x["id"] for x in ops.inbox_list()["items"]] == [i]
    assert ops.inbox_skip(i)["kept"] and ops.queue_item(i)["item"]["status"] == "done" and f.exists()
    ops.queue_add({"title": "T", "artist": "A"})
    with pytest.raises(OpsError) as e:
        ops.queue_rematch(i)
    assert e.value.code == "already_queued"
