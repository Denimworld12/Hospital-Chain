"""What the hub sees of a run: status numbers while it is on, and the agreed model only after it finished.

A real three-hospital Q-GADMM chain over HTTP (chain_harness.py). While the run is on, nothing that goes to the hub
carries a weight vector: not a node's telemetry (every write the observer would ingest), and not any endpoint the
dashboard reads (GET /model, /status, /metrics). GET /model?weights=true refuses until the run has finished at
consensus, and then serves the agreed model.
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

    # paused is mid-run too
    assert nodes["hospital-a"].post("/round/pause").status_code == 200
    wait_until(lambda: all(s.status()["run_state"] == "paused" for s in nodes.values()), 30, "the pause")
    for s in nodes.values():
        assert model(s, weights=True).status_code == 409
        seen.append(model(s).json())
    assert nodes["hospital-a"].post("/round/resume").status_code == 200

    # what each node has sent to the hub so far: telemetry and audit events, as the observer would ingest them
    for s in nodes.values():
        seen += [s.db.audits, s.db.metrics, s.db.sent, s.db.writes]
    assert seen and not weight_arrays(seen, d), "a weight vector reached a hub-bound message mid-run"
    # and the check does find one: a node's current weights, if they were in there
    assert weight_arrays([seen, {"theta": nodes["hospital-b"].engine.model_weights()}], d)
    assert weight_arrays(json.dumps([float(w) for w in nodes["hospital-b"].engine.model_weights()]), d)

    # after the run finished at consensus the agreed model is published
    wait_until(lambda: all(s.status()["run_state"] == "completed" for s in nodes.values()), 120, "consensus", 0.2)
    for s in nodes.values():
        status = model(s).json()
        assert status["final"] is True and "weights" not in status
    final = model(nodes["hospital-a"], weights=True)
    assert final.status_code == 200, final.text
    weights = final.json()["weights"]
    assert len(weights) == d
    assert np.allclose(weights, nodes["hospital-a"].engine.model_weights())
