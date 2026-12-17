"""What the hub sees of a run: status numbers while it is on, and the agreed model only after it finished.

A real three-hospital Q-GADMM chain over HTTP (chain_harness.py). While the run is on, nothing that goes to the hub
carries a weight vector: not a node's telemetry (every write the observer would ingest), and not any endpoint the
dashboard reads (GET /model, /status, /metrics). GET /model?weights=true refuses until the node's own run completed
at consensus AND the organiser released it (POST /model/release), and then serves the agreed model. A run that is
paused, stopped, or ended at the round limit never opens it, nor does consensus detected while the run still goes.
"""

import json

import httpx
import numpy as np
import pytest

from chain_harness import AUTH, NodeServer, wait_until, write_configs

CHAIN = ["hospital-a", "hospital-b", "hospital-c"]


@pytest.fixture
def chain(tmp_path):
    cfgs = write_configs(tmp_path, CHAIN, round_pause_s=0.03)
    nodes = {n: NodeServer(p).start() for n, p in cfgs.items()}
    yield nodes
    for s in nodes.values():
        s.stop()


def weight_arrays(value, d: int) -> list:
    """Every sequence of at least d numbers anywhere in `value` (a weight vector, or anything shaped like one),
    including inside JSON-encoded strings and numpy arrays."""
    if isinstance(value, np.ndarray):
        return [value] if value.size >= d else []
    if isinstance(value, (bytes, bytearray)):
        return [value] if len(value) >= 8 * d else []
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except ValueError:
            return []
        return weight_arrays(decoded, d) if isinstance(decoded, (list, dict)) else []
    if isinstance(value, dict):
        return [a for v in value.values() for a in weight_arrays(v, d)]
    if isinstance(value, (list, tuple)):
        if len(value) >= d and all(isinstance(x, (int, float, np.number)) and not isinstance(x, bool) for x in value):
            return [value]
        return [a for v in value for a in weight_arrays(v, d)]
    return []


def model(node: NodeServer, weights: bool = False) -> httpx.Response:
    return httpx.get(f"{node.url}/model", params={"weights": "true"} if weights else None, headers=AUTH, timeout=10)


def release(node: NodeServer, run_id: str) -> httpx.Response:
    return node.post("/model/release", json={"run_id": run_id})


def assert_closed(node: NodeServer, run_id: str) -> None:
    """Neither the weights nor the organiser's release are accepted for this node now."""
    assert release(node, run_id).status_code == 409
    got = model(node, weights=True)
    assert got.status_code == 409, got.text
    assert model(node).json()["final"] is False


def test_no_weights_reach_the_hub_mid_run_and_the_agreed_model_after_consensus(chain):
    nodes = chain
    d = nodes["hospital-a"].engine.d
    r = nodes["hospital-a"].post("/round/start", json={"rounds": 400}).json()
    assert r["status"] == "started"
    wait_until(lambda: all(s.status()["current_round"] >= 3 for s in nodes.values()), 60, "a few rounds")

    seen = []  # everything a hub-side reader gets from the nodes mid-run
    for s in nodes.values():
        m = model(s)
        assert m.status_code == 200
        body = m.json()
        assert body["run_state"] == "running" and body["final"] is False, body
        assert body["round"] is not None and body["max_residual"] is not None and body["held_out"]["n_test"] > 0
        refused = model(s, weights=True)
        assert refused.status_code == 409, refused.text
        seen += [body, refused.json(), s.status(), s.metrics()]

    # paused is mid-run too, even with consensus already detected (the window before the agreed stop round)
    run_id = r["run_id"]
    b = nodes["hospital-b"].runner
    assert nodes["hospital-a"].post("/round/pause").status_code == 200
    wait_until(lambda: all(s.status()["run_state"] == "paused" for s in nodes.values()), 30, "the pause")
    b.converged_round = b.current_round
    for s in nodes.values():
        assert_closed(s, run_id)
        seen.append(model(s).json())
    assert nodes["hospital-a"].post("/round/resume").status_code == 200
    wait_until(lambda: nodes["hospital-b"].status()["run_state"] == "running", 30, "the resume")
    assert model(nodes["hospital-b"]).json()["converged_round"] is not None
    assert_closed(nodes["hospital-b"], run_id)  # running, with consensus detected: still closed
    b.converged_round = None  # back to the honest detection

    # what each node has sent to the hub so far: telemetry and audit events, as the observer would ingest them
    for s in nodes.values():
        seen += [s.db.audits, s.db.metrics, s.db.sent, s.db.writes]
    assert seen and not weight_arrays(seen, d), "a weight vector reached a hub-bound message mid-run"
    # and the check does find one: a node's current weights, if they were in there
    assert weight_arrays([seen, {"theta": nodes["hospital-b"].engine.model_weights()}], d)
    assert weight_arrays(json.dumps([float(w) for w in nodes["hospital-b"].engine.model_weights()]), d)

    # after the run finished at consensus: closed until the organiser releases it, then the agreed model
    wait_until(lambda: all(s.status()["run_state"] == "completed" for s in nodes.values()), 120, "consensus", 0.2)
    for s in nodes.values():
        status = model(s).json()
        assert status["consensus"] is True and status["final"] is False and "weights" not in status
        assert model(s, weights=True).status_code == 409
    assert release(nodes["hospital-a"], "run-other").status_code == 409
    assert release(nodes["hospital-a"], run_id).status_code == 200
    assert model(nodes["hospital-b"], weights=True).status_code == 409, "the release is per node"
    final = model(nodes["hospital-a"], weights=True)
    assert final.status_code == 200, final.text
    weights = final.json()["weights"]
    assert len(weights) == d
    assert np.allclose(weights, nodes["hospital-a"].engine.model_weights())


def test_a_run_that_ended_at_the_round_limit_or_was_stopped_never_opens_the_weights(chain):
    nodes = chain
    a = nodes["hospital-a"]
    first = a.post("/round/start", json={"rounds": 5}).json()["run_id"]
    wait_until(lambda: all(s.status()["run_state"] == "ended_without_consensus" for s in nodes.values()), 60,
               "the round limit")
    for s in nodes.values():
        assert s.status()["converged_round"] is None
        assert model(s).json()["consensus"] is False
        assert_closed(s, first)

    second = a.post("/round/start", json={"rounds": 400}).json()["run_id"]
    wait_until(lambda: all(s.status()["run_id"] == second and s.status()["current_round"] >= 2
                           for s in nodes.values()), 60, "the second run")
    assert a.post("/round/stop").status_code == 200
    wait_until(lambda: all(s.status()["run_state"] == "stopped" for s in nodes.values()), 30, "the stop")
    for s in nodes.values():
        assert_closed(s, second)


def test_a_release_opens_only_its_own_run(chain):
    """The organiser's release for one run never opens a later run's weights, even on the hospital it released."""
    nodes = chain
    a = nodes["hospital-a"]
    finished = lambda: all(s.status()["run_state"] == "completed" for s in nodes.values())  # noqa: E731
    first = a.post("/round/start", json={"rounds": 400}).json()["run_id"]
    wait_until(finished, 120, "run 1 consensus", 0.2)
    assert release(a, first).status_code == 200 and model(a, weights=True).status_code == 200

    second = a.post("/round/start", json={"rounds": 400}).json()["run_id"]
    assert second != first
    wait_until(lambda: all(s.status()["run_id"] == second for s in nodes.values()) and finished(), 120,
               "run 2 consensus", 0.2)
    status = model(a).json()
    assert status["consensus"] is True and status["final"] is False, status
    assert model(a, weights=True).status_code == 409, "run 1's release must not open run 2"
    assert release(a, first).status_code == 409, "nor can run 1's release be replayed for it"
    assert release(a, second).status_code == 200 and model(a, weights=True).json()["run_id"] == second
