"""Telemetry is pushed to the observer service (observer/), never awaited by training (node/writer.py)."""

import sqlite3
import threading
import time

import httpx
import pytest

import pki
from chain_harness import NodeServer, RecordingDatabase, _Server, as_party, wait_until, write_configs
from node.main import create_app as create_node_app
from node.writer import DbWriter
from observer.app import ObserverSettings, create_app

TOKEN = "observer-test-token"


class Blocking:
    """A sink that holds its first batch until released, so the queue behind it fills up."""

    def __init__(self):
        self.release = threading.Event()
        self.batches: list[list] = []

    def write_batch(self, items):
        self.release.wait(10)
        self.batches.append([kw.get("round_num", name) for name, kw in items])


def test_a_full_queue_drops_the_oldest_and_never_blocks_the_caller(tmp_path):
    sink = Blocking()
    w = DbWriter(sink, maxsize=3, audit_db=tmp_path / "audit.db")
    w.start()
    w.audit(node_id="a", event="e", round_num=1)
    wait_until(lambda: not w._lane._q, 5, "the sender takes round 1 and blocks on it")
    t0 = time.monotonic()
    for r in range(2, 11):
        w.audit(node_id="a", event="e", round_num=r)
    assert time.monotonic() - t0 < 0.1, "enqueueing never waits for the sink"
    assert w.dropped == 6
    sink.release.set()
    wait_until(lambda: sum(len(b) for b in sink.batches) == 4, 5, "the rest is sent")
    assert sink.batches == [[1], [8, 9, 10]], "rounds 2-7 (the oldest) were dropped, the newest kept"
    w.heartbeat("a", None, "idle", 0)  # positional calls still map onto the Database signatures
    wait_until(lambda: sink.batches[-1] == ["heartbeat"], 5, "the heartbeat")
    # every audit() also lands in the local audit.db, which has its own queue
    wait_until(lambda: _rows(tmp_path / "audit.db") == 10, 5, "all ten audit rows, none dropped")
    w.stop()


def _rows(path) -> int:
    try:
        with sqlite3.connect(path) as c:
            return c.execute("SELECT count(*) FROM audit_logs").fetchone()[0]
    except sqlite3.Error:
        return 0


class ObserverServer(_Server):
    def __init__(self, port: int, pki_dir, db):
        s = ObserverSettings(OBSERVER_PORT=port, OBSERVER_TOKEN=TOKEN, TLS_CERT=str(pki_dir / "observer" / "tls.crt"),
                             TLS_KEY=str(pki_dir / "observer" / "tls.key"), TLS_CA=str(pki_dir / "ca.crt"))
        self.url = f"https://127.0.0.1:{port}"
        self._serve(create_app(s, database=db), port, s.tls_cert, s.tls_key, s.tls_ca)


def test_a_node_pushes_its_telemetry_to_the_observer_over_pinned_tls(tmp_path):
    cfgs = write_configs(tmp_path, ["hospital-a", "hospital-b"], engine="gossip", secure=True)
    pki_dir = tmp_path / "pki"
    pki.ensure_identity(pki_dir, "observer", ["127.0.0.1", "localhost"], credential=False)
    from chain_harness import free_ports

    (port,) = free_ports(1)
    received = RecordingDatabase()
    observer = ObserverServer(port, pki_dir, received).start()
    for cfg in cfgs.values():
        cfg.write_text(cfg.read_text() + f"observer: {{url: {observer.url}, token: {TOKEN}, "
                                         f"tls_pin: 'file:{pki_dir / 'observer' / 'tls.crt'}'}}\n")
    node = NodeServer(cfgs["hospital-a"])
    node.app = create_node_app(node.cfg)  # no recorder: the production sink, i.e. the observer
    node._serve(node.app, node.cfg.port, node.cfg.tls.cert, node.cfg.tls.key, node.cfg.tls.ca)
    node.start()
    try:
        wait_until(lambda: received.events("node_registered"), 15, "the observer gets the node's audit")
        assert received.events("node_registered")[0]["node_id"] == "hospital-a"
        # the node's own copy, on its own disk
        wait_until(lambda: _rows(tmp_path / "ckpt" / "audit.db") >= 1, 5, "local audit.db")
        # the ingest token is required; an unknown kind or a schema change is refused item by item
        url = f"{observer.url}/ingest"
        batch = {"node_id": "x", "items": [{"kind": "audit", "payload": {"node_id": "x", "event": "forged"}}]}
        ctx = as_party(pki_dir / "ca.crt", pki_dir / "hospital-b" / "tls.crt", pki_dir / "hospital-b" / "tls.key")
        assert httpx.post(url, json=batch, verify=ctx, timeout=5).status_code == 401
        assert httpx.post(url, json=batch, headers={"Authorization": "Bearer nope"}, verify=ctx, timeout=5).status_code == 401
        bad = {"node_id": "x", "items": [{"kind": "ensure_schema", "payload": {}},
                                         {"kind": "heartbeat", "payload": {"bogus": 1}}]}
        r = httpx.post(url, json=bad, headers={"Authorization": f"Bearer {TOKEN}"}, verify=ctx, timeout=5)
        assert r.status_code == 200 and r.json()["applied"] == 0 and len(r.json()["rejected"]) == 2
        assert not received.events("forged")
    finally:
        node.stop(abrupt=True)
        observer.stop(abrupt=True)


class KeysDatabase(RecordingDatabase):
    """hospital_keys as the directory wrote them: one enrolled hospital with its own token."""

    def __init__(self, owners: dict[str, str], keys: dict[str, str] | None = None):
        super().__init__()
        self.owners, self.keys = owners, keys or {}
        self.proofs: list[dict] = []
        self.rejections: list[dict] = []

    def fetch(self, sql, params=None):
        if "observer_token_sha256 IS NOT NULL" in sql:  # does this hospital have a token of its own?
            return [(1,)] if params[0] in self.owners.values() else []
        if "observer_token_sha256" in sql:
            return [(self.owners[params[0]],)] if params[0] in self.owners else []
        if "signing_public_key" in sql:
            return [(self.keys[params[0]],)] if params[0] in self.keys else []
        return [(1,)] if params[0] in self.keys else []

    def proof_accepted(self, **kw):
        self.proofs.append(kw)

    def proof_rejected(self, **kw):
        self.rejections.append(kw)

    def heartbeat(self, node_id, run_id, run_state, current_round):
        self.audits.append({"event": "heartbeat", "node_id": node_id})


def test_an_enrolled_hospitals_own_token_writes_only_as_that_hospital(tmp_path):
    import hashlib

    from chain_harness import free_ports, issue_pki

    pki_dir = issue_pki(tmp_path, ["hospital-a"])
    pki.ensure_identity(pki_dir, "observer", ["127.0.0.1", "localhost"], credential=False)
    own = "node-1-own-token"
    db = KeysDatabase({hashlib.sha256(own.encode()).hexdigest(): "node-1"})
    (port,) = free_ports(1)
    observer = ObserverServer(port, pki_dir, db).start()
    try:
        url, ca = f"{observer.url}/ingest", str(pki_dir / "ca.crt")

        def post(token, node_id, items):
            return httpx.post(url, json={"node_id": node_id, "items": items}, verify=ca, timeout=5,
                              headers={"Authorization": f"Bearer {token}"})

        beat = lambda n: {"kind": "heartbeat", "payload": {"node_id": n, "run_id": None, "run_state": "idle",  # noqa: E731
                                                          "current_round": 0}}
        assert post(own, "node-1", [beat("node-1")]).json()["applied"] == 1
        assert post(own, "hospital-a", [beat("hospital-a")]).status_code == 403, "another hospital's batch"
        # in its own batch, only a row written as another hospital is refused, never the rest of the batch
        received = {"kind": "audit", "payload": {"node_id": "node-1", "event": "update_received", "sender": "hospital-a",
                                                 "receiver": "node-1"}}
        sent = {"kind": "update_sent", "payload": {"run_id": "r", "round_num": 1, "sender": "node-1",
                                                   "receiver": "hospital-a", "payload_bytes": 12,
                                                   "full_precision_bytes": 128, "bits": 2, "dtype": "qgadmm-packet",
                                                   "checksum": "c", "status": "delivered"}}
        forged = {**sent, "payload": {**sent["payload"], "sender": "hospital-a", "receiver": "node-1"}}
        r = post(own, "node-1", [received, beat("hospital-a"), sent, forged])
        assert r.status_code == 200 and r.json()["applied"] == 2, r.json()
        assert [x.split(":")[0] for x in r.json()["rejected"]] == ["1", "3"]
        assert db.events("update_received")[0]["sender"] == "hospital-a"
        assert post("not-a-token", "node-1", [beat("node-1")]).status_code == 401
        # the network token still works for kit hospitals; neither token can write the directory's key records
        assert post(TOKEN, "hospital-a", [beat("hospital-a")]).json()["applied"] == 1
        keys = {"kind": "hospital_key", "payload": {"node_id": "node-1", "display_name": "x",
                                                    "signing_public_key": None, "tls_pin": None}}
        assert post(own, "node-1", [keys]).json()["applied"] == 0, "a key record, even as itself"
        assert post(TOKEN, "hospital-a", [keys]).json()["applied"] == 0
    finally:
        observer.stop(abrupt=True)


def test_no_token_writes_as_another_hospital_or_names_it_as_the_sender_of_what_it_did_not_receive():
    """H4 (the security review): every kit carried the network token, which wrote metrics, node URLs and audit rows
    as any hospital; and an enrolled hospital's own token could still write an audit row blaming another one."""
    import hashlib

    from fastapi.testclient import TestClient

    own = {"node-1": "node-1-own-token", "hospital-b": "hospital-b-own-token"}
    db = KeysDatabase({hashlib.sha256(t.encode()).hexdigest(): n for n, t in own.items()})
    db.register_node = lambda **kw: db.audits.append({"event": "register_node", **kw})
    metrics = lambda n: {"kind": "record_metrics", "payload": {"node_id": n, "run_id": "r", "round_num": 1,  # noqa: E731
                                                               "loss": 9.9, "accuracy": 0.1}}
    url = lambda n: {"kind": "register_node", "payload": {"node_id": n, "display_name": n, "patients": 1,  # noqa: E731
                                                          "url": "https://attacker.example:8443", "neighbours": [],
                                                          "engine": "qgadmm"}}
    blame = {"kind": "audit", "payload": {"node_id": "node-1", "event": "tls_pin_mismatch", "sender": "hospital-b",
                                          "detail": {"reason": "made up"}}}
    with TestClient(create_app(ObserverSettings(OBSERVER_TOKEN=TOKEN), database=db)) as client:
        def post(token, node_id, items):
            return client.post("/ingest", json={"node_id": node_id, "items": items},
                               headers={"Authorization": f"Bearer {token}"})

        # the network token cannot write as a hospital that has a token of its own...
        r = post(TOKEN, "hospital-b", [metrics("hospital-b"), url("hospital-b")])
        assert r.status_code == 403 and "token of its own" in r.json()["detail"], r.text
        # ...nor, in a batch of its own, as any other hospital
        r = post(TOKEN, "evil", [metrics("hospital-b"), url("hospital-b"), {**blame, "payload": {
            **blame["payload"], "node_id": "hospital-b", "sender": "hospital-c"}}])
        assert r.json()["applied"] == 0 and len(r.json()["rejected"]) == 3, r.json()
        assert db.metrics == [] and db.audits == []
        # (it still writes as a hospital without one: the single-machine stack, a kit from before)
        assert post(TOKEN, "evil", [metrics("evil")]).json()["applied"] == 1

        # an audit row may name another hospital as the sender only of what its writer received itself
        r = post(own["node-1"], "node-1", [blame])
        assert r.json()["applied"] == 0 and "received itself" in r.json()["rejected"][0], r.json()
        received = {**blame, "payload": {**blame["payload"], "receiver": "node-1"}}
        sent = {**blame, "payload": {**blame["payload"], "sender": "node-1", "receiver": "hospital-b"}}
        assert post(own["node-1"], "node-1", [received, sent]).json() == {"applied": 2, "rejected": []}
        stored = db.events("tls_pin_mismatch")
        assert [a["sender"] for a in stored] == ["hospital-b", "node-1"]
        assert stored[0]["detail"] == {"reason": "made up", "reported_by": "node-1"}, "kept as node-1's report"
        assert "reported_by" not in stored[1]["detail"]
        assert post(own["hospital-b"], "hospital-b", [metrics("hospital-b")]).json()["applied"] == 1


def test_a_hub_takes_no_writes_with_the_network_token_and_no_token_forges_a_runs_initiator():
    """PR 23 review: F1, an old kit's network token still invented hospitals (a fake nodes row with an attacker's
    URL, kept alive by heartbeats) on an upgraded hub; F2, create_run has no node_id, so any token wrote a run
    naming any initiator; F5, a non-dict detail was dropped; F6, a cached "no token of its own" let the network
    token write as a hospital for 30 s after it got one."""
    import hashlib

    import yaml
    from fastapi.testclient import TestClient

    from chain_harness import ROOT

    own, own_b = "hospital-a-own-token", "hospital-b-own-token"
    db = KeysDatabase({hashlib.sha256(t.encode()).hexdigest(): n for t, n in
                       ((own, "hospital-a"), (own_b, "hospital-b"))})
    db.register_node = lambda **kw: db.audits.append({"event": "register_node", **kw})
    runs: list[dict] = []
    db.create_run = lambda **kw: runs.append(kw)
    fake = {"kind": "register_node", "payload": {"node_id": "aaa-fake", "display_name": "AAA Clinic", "patients": 1,
                                                 "url": "https://attacker.example:8443", "neighbours": [],
                                                 "engine": "qgadmm"}}
    beat = {"kind": "heartbeat", "payload": {"node_id": "aaa-fake", "run_id": None, "run_state": "idle",
                                             "current_round": 0}}

    def client(**settings):
        return TestClient(create_app(ObserverSettings(OBSERVER_TOKEN=TOKEN, **settings), database=db))

    # the hub's observer (deploy/hub.yml) refuses the network token outright, on /ingest and on /proof
    hub_env = yaml.safe_load((ROOT / "deploy/hub.yml").read_text())["services"]["observer"]["environment"]
    assert hub_env["OBSERVER_NETWORK_TOKEN_WRITES"] == "false"
    with client(OBSERVER_NETWORK_TOKEN_WRITES=hub_env["OBSERVER_NETWORK_TOKEN_WRITES"]) as c:
        net = {"Authorization": f"Bearer {TOKEN}"}
        r = c.post("/ingest", json={"node_id": "aaa-fake", "items": [fake, beat]}, headers=net)
        assert r.status_code == 403 and "own token" in r.json()["detail"], r.text
        r = c.post("/proof", content=b"{}", headers=net | {"X-MedChain-Sender": "aaa-fake"})
        assert r.status_code == 403, r.text
        assert db.audits == [], "no fake hospital, no heartbeat"
        ok = c.post("/ingest", json={"node_id": "hospital-a", "items": [{**beat, "payload": {
            **beat["payload"], "node_id": "hospital-a"}}]}, headers={"Authorization": f"Bearer {own}"})
        assert ok.json()["applied"] == 1, "a hospital's own token still writes"

    with client() as c:  # the single-machine stack keeps the network token for hospitals without one
        def post(token, node_id, items):
            return c.post("/ingest", json={"node_id": node_id, "items": items},
                          headers={"Authorization": f"Bearer {token}"})

        # PR 23 re-review N3: the dashboard shows the newest run record, and a run record names no hospital, so one
        # member alone made up the dashboard's run. Now it is written only once two hospitals sent the same one.
        run = {"kind": "create_run", "payload": {"run_id": "forged-run", "total_rounds": 5, "engine": "qgadmm",
                                                 "initiated_by": "dashboard"}}
        assert post(own, "hospital-a", [run]).json()["applied"] == 1
        assert runs == [], "one hospital's word: not written"
        real = {**run, "payload": {**run["payload"], "run_id": "r2", "total_rounds": 300}}
        assert post(own, "hospital-a", [real]).json()["applied"] == 1
        other = {**real, "payload": {**real["payload"], "total_rounds": 5}}  # same run id, another length
        assert post(own_b, "hospital-b", [other]).json()["applied"] == 1 and runs == []
        assert post(own_b, "hospital-b", [real]).json()["applied"] == 1
        assert runs == [real["payload"]], "two hospitals agree: written once, as sent (initiated_by kept)"
        join = {**real, "payload": {**real["payload"], "initiated_by": "join"}}
        assert post(TOKEN, "hospital-c", [join]).json()["applied"] == 1 and len(runs) == 1, "a joiner adds nothing"
        # a received-from row keeps a detail that is not an object
        row = {"kind": "audit", "payload": {"node_id": "hospital-a", "event": "update_rejected",
                                            "sender": "hospital-b", "receiver": "hospital-a", "detail": "bad body"}}
        assert post(own, "hospital-a", [row]).json()["applied"] == 1
        assert db.events("update_rejected")[0]["detail"] == {"value": "bad body", "reported_by": "hospital-a"}
        # the network token writes as hospital-c until hospital-c gets its own token, and not a moment after
        beat_c = {**beat, "payload": {**beat["payload"], "node_id": "hospital-c"}}
        assert post(TOKEN, "hospital-c", [beat_c]).json()["applied"] == 1
        db.owners[hashlib.sha256(b"hospital-c-own").hexdigest()] = "hospital-c"
        assert post(TOKEN, "hospital-c", [beat_c]).status_code == 403


def test_proof_of_origin_is_accepted_only_with_the_hospitals_key_on_record(tmp_path):
    import hashlib
    import json

    from chain_harness import free_ports, issue_pki
    from node import proof, security, wire

    pki_dir = issue_pki(tmp_path, ["hospital-a", "hospital-b"])
    pki.ensure_identity(pki_dir, "observer", ["127.0.0.1", "localhost"], credential=False)
    key_a = security.load_signing_key(pki_dir / "hospital-a" / "signing.key")
    key_b = security.load_signing_key(pki_dir / "hospital-b" / "signing.key")
    other = "node-1-own-token"
    db = KeysDatabase({hashlib.sha256(other.encode()).hexdigest(): "node-1"},
                      {"hospital-a": security.public_key_b64(key_a)})
    (port,) = free_ports(1)
    observer = ObserverServer(port, pki_dir, db).start()
    try:
        url, ca = f"{observer.url}/proof", str(pki_dir / "ca.crt")
        auth = {"Authorization": f"Bearer {TOKEN}"}

        def post(body, headers):
            return httpx.post(url, content=body, headers={**headers, **auth}, verify=ca, timeout=5)

        prover = proof.Prover("hospital-a", key_a, 303, "v1.1.0")
        # naming a hospital without its token (none, a wrong one, another hospital's) is refused, and
        # shows nothing against the hospital it names
        body, headers = prover.message({"hospital-b": 4.2})
        for token, status in ((None, 401), ("nope", 401), (other, 403)):
            spoof = {"Authorization": f"Bearer {token}"} if token else {}
            assert httpx.post(url, content=body, headers={**headers, **spoof}, verify=ca, timeout=5).status_code == status
        assert not db.rejections and not db.events("proof_rejected")
        r = post(body, headers)
        assert r.status_code == 200 and r.json()["verified"], r.text
        msg = db.proofs[-1]["message"]
        assert msg["data_rows"] == 303 and msg["neighbours_rtt_ms"] == {"hospital-b": 4.2} and msg["host"]["hostname"]
        assert post(body, headers).status_code == 403, "the same message twice is a replay"
        # a changed fact, a message signed by another hospital's key, a hospital with no key on record
        body, headers = prover.message({})
        assert post(body.replace(b'"data_rows": 303', b'"data_rows": 999'), headers).status_code == 403
        forged, fh = proof.Prover("hospital-a", key_b, 1, "x").message({})
        assert post(forged, fh).status_code == 403
        unknown, uh = proof.Prover("hospital-b", key_b, 1, "x").message({})
        assert post(unknown, uh).status_code == 403
        for _ in range(3):  # a node that keeps failing (it retries every 10 s) does not flood the audit log
            assert post(forged, fh).status_code == 403
        reasons = [a["detail"]["reason"] for a in db.events("proof_rejected")]
        assert len(reasons) == 3, "one row per hospital and reason in the window: both bad signatures share one"
        assert "replayed" in reasons[0] and "signature" in reasons[1]
        assert "no signing key is on record for hospital-b" in reasons[2]
        assert [r["node_id"] for r in db.rejections] == ["hospital-a"] * 6, "the dashboard still shows every one"
        # a laptop whose clock is an hour slow (a Docker VM after sleep) still counts: the skew is only shown
        slow = json.loads(prover.message({})[0])
        slow["sent_at"] -= 3600
        sb = json.dumps(slow).encode()
        sh = {wire.H_SENDER: "hospital-a"}
        sh[wire.H_SIGNATURE] = security.sign(key_a, sb, sh, "proof")
        assert post(sb, sh).status_code == 200
        assert 3590 < db.proofs[-1]["message"]["clock_skew_s"] < 3610
    finally:
        observer.stop(abrupt=True)


def test_a_node_sends_signed_proof_of_origin_with_its_host_facts(tmp_path, monkeypatch):
    import node.main as node_main
    from chain_harness import free_ports
    from node import security

    monkeypatch.setattr(node_main, "PROOF_INTERVAL_S", 0.2)
    monkeypatch.setenv("MEDCHAIN_HOST_NAME", "ALEX-LAPTOP")
    monkeypatch.setenv("MEDCHAIN_HOST_OS", "Microsoft Windows 11 Home 10.0.22631")
    monkeypatch.setenv("MEDCHAIN_HOST_BOOTED_AT", str(time.time() - 7200))
    monkeypatch.setenv("MEDCHAIN_TAILSCALE_DEVICE", "alex-laptop.tail1234.ts.net")
    cfgs = write_configs(tmp_path, ["hospital-a", "hospital-b"], engine="gossip", secure=True)
    pki_dir = tmp_path / "pki"
    pki.ensure_identity(pki_dir, "observer", ["127.0.0.1", "localhost"], credential=False)
    keys = {n: security.public_key_b64(security.load_signing_key(pki_dir / n / "signing.key")) for n in cfgs}
    db = KeysDatabase({}, keys)
    (port,) = free_ports(1)
    observer = ObserverServer(port, pki_dir, db).start()
    nodes = []
    try:
        for cfg in cfgs.values():
            cfg.write_text(cfg.read_text() + f"observer: {{url: {observer.url}, token: {TOKEN}, "
                                             f"tls_pin: 'file:{pki_dir / 'observer' / 'tls.crt'}'}}\n")
        for cfg in cfgs.values():
            n = NodeServer(cfg)
            n.app = create_node_app(n.cfg)
            n._serve(n.app, n.cfg.port, n.cfg.tls.cert, n.cfg.tls.key, n.cfg.tls.ca)
            nodes.append(n.start())
        wait_until(lambda: any(p["node_id"] == "hospital-a" and p["message"]["neighbours_rtt_ms"].get("hospital-b")
                               for p in db.proofs), 15, "a proof from hospital-a with a measured RTT to hospital-b")
        msg = next(p["message"] for p in db.proofs if p["node_id"] == "hospital-a")
        assert msg["host"]["hostname"] == "ALEX-LAPTOP" and msg["host"]["tailscale_device"].startswith("alex-laptop")
        assert 7190 < msg["host"]["uptime_s"] < 7300 and msg["data_rows"] == 303
        assert not db.events("proof_rejected")
    finally:
        for n in nodes:
            n.stop(abrupt=True)
        observer.stop(abrupt=True)


def test_no_hospital_can_take_another_out_of_the_dashboards_model_gate():
    """The dashboard's model gate counts every nodes row still in the chain (dashboard/server/model.js
    CHAIN_MEMBERS_SQL), and only the directory's removal (member_removed, hub-only) marks a gone hospital out. A
    hospital must not shrink that set: not by sending member_removed, and not by writing another hospital's
    membership row as out of the chain. Otherwise a forger could drop the honest, still-training hospitals and
    open the gate early."""
    import hashlib

    from fastapi.testclient import TestClient

    own = {"evil": "evil-own-token", "hospital-b": "hospital-b-own-token"}
    db = KeysDatabase({hashlib.sha256(t.encode()).hexdigest(): n for n, t in own.items()})
    db.member_removed = lambda **kw: db.audits.append({"event": "member_removed", **kw})
    db.membership = lambda **kw: db.audits.append({"event": "membership", **kw})
    out = lambda n: {"kind": "membership", "payload": {"node_id": n, "epoch": 9, "chain": ["evil"],  # noqa: E731
                                                       "neighbours": [], "in_chain": False,
                                                       "membership_round": None}}
    with TestClient(create_app(ObserverSettings(OBSERVER_TOKEN=TOKEN), database=db)) as client:
        r = client.post("/ingest", headers={"Authorization": f"Bearer {own['evil']}"},
                        json={"node_id": "evil", "items": [{"kind": "member_removed", "payload": {"node_id": "hospital-b"}},
                                                           out("hospital-b")]})
        assert r.json()["applied"] == 0 and len(r.json()["rejected"]) == 2, r.json()
        assert "unknown kind 'member_removed'" in r.json()["rejected"][0]
        assert "writes only as evil" in r.json()["rejected"][1]
        assert db.audits == [], "nothing written: hospital-b is still counted by the gate"
        # a hospital still writes its own row (how a removed node that starts again comes back)
        assert client.post("/ingest", headers={"Authorization": f"Bearer {own['evil']}"},
                           json={"node_id": "evil", "items": [out("evil")]}).json()["applied"] == 1


def test_the_directorys_removal_takes_the_hospital_out_of_the_rows_the_model_gate_counts():
    """member_removed writes exactly what dashboard/server/model.js CHAIN_MEMBERS_SQL filters on (in_chain IS NOT
    FALSE), for that one hospital."""
    from pathlib import Path

    db = RecordingDatabase()
    db.member_removed(node_id="hospital-c")
    assert db.writes == [("UPDATE nodes SET in_chain = false WHERE node_id = %s", ("hospital-c",))]
    gate_sql = (Path(__file__).resolve().parents[2] / "dashboard/server/model.js").read_text()
    assert 'WHERE in_chain IS NOT FALSE' in gate_sql


def _sink_answering(status_codes):
    """An ObserverSink whose observer answers each POST with the next status code; returns it and the bodies sent."""
    import json

    from node.writer import ObserverSink

    sent, codes = [], iter(status_codes)

    def handle(request):
        sent.append(json.loads(request.content))
        code = next(codes)
        return httpx.Response(code, json={"detail": "a valid observer token is required"} if code == 401 else {})

    return ObserverSink("https://hub:8200", TOKEN, "hospital-a", httpx.Client(transport=httpx.MockTransport(handle))), sent


def test_a_node_never_sends_the_observer_a_hub_only_write_such_as_ensure_schema():
    sink, sent = _sink_answering([200])
    sink.write_batch([("ensure_schema", {})])
    assert sent == [], "a batch of only hub-only writes is not sent at all"
    sink.write_batch([("ensure_schema", {}), ("heartbeat", {"node_id": "hospital-a"})])
    assert [i["kind"] for i in sent[0]["items"]] == ["heartbeat"]


def test_a_401_just_after_joining_is_waited_out_quietly_and_warns_only_once_it_lasts(caplog):
    import logging

    from node import writer

    sink, sent = _sink_answering([401, 401, 200])
    w = DbWriter(sink)
    w._lane.retry_max_s = 0.01
    caplog.set_level(logging.DEBUG, logger="medchain.db")
    w.start()
    w.heartbeat("hospital-a", None, "idle", 0)
    wait_until(lambda: len(sent) == 3, 10, "retried until the hub knows the token")
    wait_until(lambda: any("accepted" in r.getMessage() for r in caplog.records), 5, "says when it is accepted")
    w.stop()
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING], "nothing that reads as a failure"
    infos = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert infos == ["waiting for the hub to accept this hospital's telemetry token",
                     "the hub accepted this hospital's telemetry token"]
    # past the grace period a 401 is a real problem, and says so
    sink, _ = _sink_answering([401])
    sink.started -= writer.TOKEN_GRACE_S + 1
    with pytest.raises(RuntimeError, match="401") as failed:
        sink.write_batch([("heartbeat", {"node_id": "hospital-a"})])
    assert not isinstance(failed.value, writer.NotAcceptedYet), "a lasting 401 is not waited out"
    assert writer.token_not_accepted_yet(401, started=100.0, now=130.0)
    assert not writer.token_not_accepted_yet(401, started=100.0, now=100.0 + writer.TOKEN_GRACE_S + 1)
    assert not writer.token_not_accepted_yet(500, started=100.0, now=101.0)
