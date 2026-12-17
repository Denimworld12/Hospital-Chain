"""Node API with no database and an unreachable neighbour (no docker needed)."""

import time
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from node import wire
from node.config import load_config
from node.db import NullDatabase
from node.main import create_app

ROOT = Path(__file__).resolve().parents[2]
SECRET = "unit-test-secret"
AUTH = {wire.H_SECRET: SECRET}


@pytest.fixture
def client(tmp_path):
    cfg = tmp_path / "node.yaml"
    cfg.write_text(
        f"""node_id: test-node
display_name: Test Node
port: 18999
data_slice: {ROOT / 'data/slices/hospital-a.csv'}
shared_secret: {SECRET}
neighbours:
  - id: peer
    url: http://127.0.0.1:9
training: {{rounds: 3}}
timing: {{heartbeat_interval_s: 5, round_timeout_s: 0.5, round_pause_s: 0}}
"""
    )
    app = create_app(load_config(cfg), database=NullDatabase())
    with TestClient(app) as c:
        yield c


def post_update(client, body, sender="peer", checksum=None, run="run-x", rnd=1, secret=SECRET):
    return client.post(
        "/update",
        content=body,
        headers={
            wire.H_SENDER: sender,
            wire.H_RUN: run,
            wire.H_ROUND: str(rnd),
            wire.H_CHECKSUM: checksum or wire.checksum(body),
            wire.H_DTYPE: "float64",
            **({wire.H_SECRET: secret} if secret is not None else {}),
        },
    )


def test_health_reports_the_image_version(tmp_path, monkeypatch):
    """A published image bakes IMAGE_VERSION in; /health says which release a remote node runs."""
    monkeypatch.setenv("IMAGE_VERSION", "v9.9.9")
    cfg = tmp_path / "node.yaml"
    cfg.write_text(f"node_id: versioned\nport: 18998\ndata_slice: {ROOT / 'data/slices/hospital-a.csv'}\n"
                   f"shared_secret: {SECRET}\nneighbours: []\n")
    with TestClient(create_app(load_config(cfg), database=NullDatabase())) as c:
        assert c.get("/health").json() == {"status": "ok", "node_id": "versioned", "image_version": "v9.9.9"}


def test_health_and_status(client):
    assert client.get("/health").json() == {"status": "ok", "node_id": "test-node", "image_version": "dev"}
    s = client.get("/status").json()
    assert s["engine"] == "naive gossip baseline"
    assert s["patients"] == 303 and s["run_state"] == "idle"
    assert [n["id"] for n in s["neighbours"]] == ["peer"]


def test_update_checks_sender_and_checksum(client):
    body = wire.encode(np.zeros(16))
    ok = post_update(client, body)
    assert ok.status_code == 200 and ok.json()["participating"] is False
    assert post_update(client, body, checksum="0" * 64).status_code == 400
    assert post_update(client, body, sender="stranger").status_code == 403


def test_update_and_round_control_require_the_shared_secret(client):
    body = wire.encode(np.zeros(16))
    assert post_update(client, body, secret=None).status_code == 401
    assert post_update(client, body, secret="wrong").status_code == 401
    assert client.post("/round/start", json={}).status_code == 401
    assert client.post("/round/start", json={}, headers={wire.H_SECRET: "wrong"}).status_code == 401
    assert client.post("/round/pause", json={}).status_code == 401
    assert client.post("/round/resume", json={}).status_code == 401
    assert client.get("/status").json()["run_state"] == "idle"
    assert client.get("/health").status_code == 200 and client.get("/metrics").status_code == 200


def test_run_survives_an_unreachable_neighbour(client):
    r = client.post("/round/start", json={}, headers=AUTH).json()
    assert r["status"] == "started" and r["rounds"] == 3
    assert r["forwarded"]["peer"].startswith("unreachable")
    assert client.post("/round/start", json={"run_id": "other"}, headers=AUTH).status_code == 409
    deadline = time.time() + 20
    while time.time() < deadline and client.get("/metrics").json()["run_state"] != "completed":
        time.sleep(0.2)
    m = client.get("/metrics").json()
    assert m["run_state"] == "completed"
    assert [h["round"] for h in m["history"]] == [1, 2, 3]
    assert all(h["neighbours_heard"] == 0 for h in m["history"])


def test_the_dashboards_admin_token_controls_runs_and_reads_the_model(tmp_path):
    """The hub's admin token (the dashboard's credential) works where the node has its hash; the node never holds
    the token itself."""
    import hashlib

    token = "the-hubs-admin-token"
    cfg = tmp_path / "node.yaml"
    cfg.write_text(f"""node_id: test-node
port: 18998
data_slice: {ROOT / 'data/slices/hospital-a.csv'}
shared_secret: {SECRET}
admin_token_sha256: {hashlib.sha256(token.encode()).hexdigest()}
checkpoint_dir: {tmp_path / 'ckpt'}
neighbours:
  - id: peer
    url: http://127.0.0.1:9
training: {{rounds: 2}}
timing: {{heartbeat_interval_s: 5, round_timeout_s: 0.3, round_pause_s: 0}}
""")
    with TestClient(create_app(load_config(cfg), database=NullDatabase())) as c:
        assert c.get("/model").status_code == 401
        assert c.get("/model", headers={wire.H_ADMIN: "wrong"}).status_code == 401
        before = c.get("/model", headers={wire.H_ADMIN: token}).json()
        assert before["run_id"] is None and before["round"] is None and before["final"] is False
        assert "weights" not in before and len(before["features"]) == 16 and before["features"][-1] == "intercept"
        assert c.get("/model?weights=true", headers={wire.H_ADMIN: token}).status_code == 409, "no finished run yet"
        assert c.post("/round/start", json={}, headers={wire.H_ADMIN: "wrong"}).status_code == 401
        r = c.post("/round/start", json={}, headers={wire.H_ADMIN: token}).json()
        assert r["status"] == "started"
        deadline = time.time() + 20
        while time.time() < deadline and c.get("/metrics").json()["run_state"] != "completed":
            time.sleep(0.2)
        done = c.get("/model", headers=AUTH).json()  # without TLS the shared secret also reads it
        assert done["run_state"] == "completed" and done["consensus"] is True and done["final"] is False
        assert c.get("/model?weights=true", headers=AUTH).status_code == 409, "not released by the organiser yet"
        assert c.post("/model/release", json={"run_id": r["run_id"]}).status_code == 401
        assert c.post("/model/release", json={"run_id": "run-other"}, headers=AUTH).status_code == 409
        assert c.post("/model/release", json={"run_id": r["run_id"]}, headers=AUTH).json()["released"] is True
        m = c.get("/model?weights=true", headers=AUTH).json()
        assert m["run_id"] == r["run_id"] and m["round"] == 2 and m["run_state"] == "completed" and m["final"]
        assert len(m["weights"]) == 16 and any(w != 0 for w in m["weights"]) and m["patients"] == 303
        assert "weights" not in c.get("/model", headers=AUTH).json(), "weights only when asked for"
        score = m["held_out"]
        assert score["n_test"] == 76 and 0.5 < score["accuracy"] <= 1 and 0.5 < score["auc"] <= 1
        assert token not in cfg.read_text()


def test_a_paused_gossip_run_keeps_its_weights(tmp_path):
    """The gossip baseline has no consensus test, so only a completed run counts: paused is still mid-run, and the
    organiser cannot release it."""
    cfg = tmp_path / "node.yaml"
    cfg.write_text(f"""node_id: test-node
port: 18996
data_slice: {ROOT / 'data/slices/hospital-a.csv'}
shared_secret: {SECRET}
checkpoint_dir: {tmp_path / 'ckpt'}
neighbours:
  - id: peer
    url: http://127.0.0.1:9
training: {{rounds: 400}}
timing: {{heartbeat_interval_s: 5, round_timeout_s: 0.1, round_pause_s: 0}}
""")
    with TestClient(create_app(load_config(cfg), database=NullDatabase())) as c:
        run_id = c.post("/round/start", json={}, headers=AUTH).json()["run_id"]
        deadline = time.time() + 20
        while time.time() < deadline and c.get("/status").json()["current_round"] < 2:
            time.sleep(0.05)
        assert c.post("/round/pause", headers=AUTH).status_code == 200
        while time.time() < deadline and c.get("/status").json()["run_state"] != "paused":
            time.sleep(0.05)
        m = c.get("/model", headers=AUTH).json()
        assert m["run_state"] == "paused" and m["consensus"] is False and m["final"] is False
        assert c.post("/model/release", json={"run_id": run_id}, headers=AUTH).status_code == 409
        assert c.get("/model?weights=true", headers=AUTH).status_code == 409
        assert c.post("/round/stop", headers=AUTH).status_code == 200
        while time.time() < deadline and c.get("/status").json()["run_state"] == "paused":
            time.sleep(0.05)
        assert c.get("/model", headers=AUTH).json()["consensus"] is False, c.get("/status").json()["run_state"]
        assert c.post("/model/release", json={"run_id": run_id}, headers=AUTH).status_code == 409


def test_leave_is_only_for_the_node_itself(client):
    """/membership/leave: a loopback call with this node's credential (the test client is not on loopback)."""
    assert client.post("/membership/leave", headers=AUTH).status_code == 403


def test_without_tls_a_node_needs_the_shared_secret(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text(f"node_id: b\nport: 1\ndata_slice: {ROOT / 'data/slices/hospital-a.csv'}\n")
    with pytest.raises(ValueError, match="needs `shared_secret`"):
        load_config(p)
    p.write_text(p.read_text() + "shared_secret: s\nadmin_token_sha256: not-a-hash\n")
    with pytest.raises(ValueError, match="admin_token_sha256"):
        load_config(p)


def test_model_endpoint_serves_an_mlp_node(tmp_path):
    """GET /model with `model: mlp`: the held-out score uses the MLP itself, and its weights are not labelled
    as one weight per feature."""
    cfg = tmp_path / "node.yaml"
    cfg.write_text(f"""node_id: test-node
port: 18997
data_slice: {ROOT / 'data/slices/hospital-a.csv'}
shared_secret: {SECRET}
engine: qgadmm
bits: 8
model: mlp
chain: [test-node, peer]
checkpoint_dir: {tmp_path / 'ckpt'}
neighbours:
  - id: peer
    url: http://127.0.0.1:9
""")
    with TestClient(create_app(load_config(cfg), database=NullDatabase())) as c:
        m = c.get("/model", headers=AUTH).json()
        assert m["model"] == "mlp" and len(m["model_spec"]) == 32 and "weights" not in m
        assert c.get("/status").json()["d"] == 545
        assert m["features"] == [] and len(m["inputs"]) == 15
        assert m["held_out"]["n_test"] == 76 and 0 <= m["held_out"]["auc"] <= 1
        assert c.get("/status").json()["model_spec"] == m["model_spec"]
