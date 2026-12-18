"""A hospital the organiser removes stays out until the organiser re-admits it (issue 65).

The organiser removed a kit hospital whose laptop had gone dark; the dialog said it needed a new invite to come back,
yet when its node started again (a wake-up, or Docker's `restart: unless-stopped`) the directory placed it straight
back in its old place, and nobody was told. A kit hospital stays in hospitals.yaml, so its credential still works:
the directory now keeps the removal and refuses its registrations, with the reason, until the organiser re-admits it.
"""

import httpx
import pytest

from chain_harness import DirectoryServer, NodeServer, RecordingDatabase, directory_configs, wait_until
from node import registered
from node.pinning import cert_file_pin
from test_enroll import ADMIN, write_hub_secrets

ABC = ["hospital-a", "hospital-b", "hospital-c"]


class Hub:
    def __init__(self, tmp_path, **kw):
        self.dir_cfg, self.cfgs = directory_configs(tmp_path, ABC, engine="gossip", **kw)
        self.dir_cfg.write_text(self.dir_cfg.read_text() + f"admin_token_file: {tmp_path / 'admin_token'}\n")
        write_hub_secrets(tmp_path)
        self.pki = tmp_path / "pki"
        self.db = RecordingDatabase()
        self.directory = DirectoryServer(self.dir_cfg, database=self.db).start()
        self.nodes = {n: NodeServer(self.cfgs[n]).start() for n in ABC}

    def admin(self, path: str, token: str = ADMIN, **body) -> httpx.Response:
        return httpx.post(f"{self.directory.url}/admin/members/{path}", json=body,
                          headers={"Authorization": f"Bearer {token}"}, verify=self.directory.verify, timeout=15)

    def chain(self) -> list[str]:
        return list(self.directory.store.latest().chain)

    def stop(self):
        for n in [*self.nodes.values(), self.directory]:
            n.stop(abrupt=True)


@pytest.fixture
def hub(tmp_path):
    h = Hub(tmp_path)
    yield h
    h.stop()


def writes(hub, fragment: str) -> list[tuple]:
    return [params for sql, params in hub.db.writes if fragment in sql]


def test_a_removed_kit_hospital_stays_out_after_its_node_restarts_until_the_organiser_readmits_it(hub, monkeypatch):
    wait_until(lambda: hub.nodes["hospital-a"].status()["chain"] == ABC, 20, "all three placed")
    hub.nodes.pop("hospital-b").stop(abrupt=True)  # its laptop goes dark
    r = hub.admin("hospital-b/remove", removed_by="arao")
    assert r.status_code == 200, r.text
    assert (r.json()["removed_from_chain"], r.json()["forgotten"], r.json()["kept_out"]) == (True, False, True)
    assert hub.chain() == ["hospital-a", "hospital-c"]
    wait_until(lambda: writes(hub, "removed_at = now()"), 5, "the dashboard told it was removed")
    assert writes(hub, "removed_at = now()") == [("arao", True, "hospital-b")]

    # the laptop wakes up: its node registers again, and is turned away with the reason
    b = NodeServer(hub.cfgs["hospital-b"]).start()
    hub.nodes["hospital-b"] = b
    wait_until(lambda: b.status()["registration"]["state"] == "refused", 20, "the directory refuses b")
    detail = b.status()["registration"]["detail"]
    assert "removed from the network by arao" in detail and "re-admits it" in detail, detail
    monkeypatch.setenv("NODE_CONFIG", str(hub.cfgs["hospital-b"]))
    code, line = registered.check()
    assert code == registered.REFUSED and "removed from the network" in line, line
    assert hub.chain() == ["hospital-a", "hospital-c"], "the restart did not put b back"
    assert any(e["event"] == "removed_refused" for e in hub.directory.store.events(1000))

    # the hospital's own rejoin request (`python -m node.leave --rejoin`) does not undo the organiser's removal
    pki = hub.pki / "hospital-b"
    own = httpx.post(f"{hub.directory.url}/register", json={
        "node_id": "hospital-b", "url": b.url, "public_key": None, "rejoin": True,
        "tls_spki_sha256": cert_file_pin(str(pki / "tls.crt"))},
        headers={"Authorization": f"Bearer {(pki / 'credential').read_text().strip()}"},
        verify=b.identity(), timeout=10)
    assert own.status_code == 403 and "re-admits it" in own.json()["detail"], own.text
    assert hub.chain() == ["hospital-a", "hospital-c"]

    # only the organiser re-admits it, with the hub's admin token; the node, still retrying, then rejoins by itself
    assert hub.admin("hospital-b/readmit", token="nope").status_code == 401
    r = hub.admin("hospital-b/readmit", readmitted_by="arao")
    assert r.status_code == 200 and r.json()["readmitted"], r.text
    assert hub.admin("hospital-b/readmit").status_code == 404, "no longer removed"
    wait_until(lambda: hub.chain() == ABC, 40, "b back in the chain after the re-admit")
    wait_until(lambda: b.status()["registration"]["state"] == "registered", 20, "b registered")
    wait_until(lambda: writes(hub, "removed_at = NULL"), 5, "the dashboard told it was re-admitted")
    events = {e["event"] for e in hub.directory.store.events(1000)}
    assert {"member_removed", "member_readmitted"} <= events


def test_only_a_removed_hospital_can_be_readmitted(hub):
    wait_until(lambda: hub.nodes["hospital-a"].status()["chain"] == ABC, 20, "all three placed")
    r = hub.admin("hospital-c/readmit")
    assert r.status_code == 404 and "not a removed hospital" in r.json()["detail"], r.text
    assert hub.chain() == ABC


def test_a_hospital_removed_while_running_is_refused_then_rejoins_on_readmit_without_a_restart(hub, monkeypatch):
    """Removed while its node runs (the likely way to undo a mistaken Remove): the node notices it is out of the
    chain, goes back to registering and is refused with the reason, and a Re-admit puts it back within seconds."""
    wait_until(lambda: hub.nodes["hospital-a"].status()["chain"] == ABC, 20, "all three placed")
    c = hub.nodes["hospital-c"]
    wait_until(lambda: c.status()["registration"]["state"] == "registered", 20, "c finished registering")
    r = hub.admin("hospital-c/remove", removed_by="arao")
    assert r.status_code == 200 and r.json()["kept_out"], r.text
    assert hub.chain() == ["hospital-a", "hospital-b"]
    wait_until(lambda: c.status()["registration"]["state"] == "refused", 30, "c, still running, is refused")
    assert "removed from the network by arao" in c.status()["registration"]["detail"]
    monkeypatch.setenv("NODE_CONFIG", str(hub.cfgs["hospital-c"]))
    code, line = registered.check()
    assert code == registered.REFUSED and "removed from the network" in line, line
    assert hub.chain() == ["hospital-a", "hospital-b"], "refused, not placed back"

    r = hub.admin("hospital-c/readmit", readmitted_by="arao")
    assert r.status_code == 200 and r.json()["readmitted"], r.text
    wait_until(lambda: hub.chain() == ABC, 30, "c back in the chain without a restart")
    wait_until(lambda: c.status()["registration"]["state"] == "registered", 20, "c registered again")
    wait_until(lambda: c.status()["chain"] == ABC, 20, "c holds the chain it is back in")


def test_a_hospital_removed_and_readmitted_during_a_run_rejoins_it_and_the_run_goes_on(tmp_path):
    """Re-admitted while the run it was removed from goes on: it joins that run again, and its neighbours' updates
    count for it again (not answered with "my copy of the run ended"), so all three keep training together."""
    hub = Hub(tmp_path, round_pause_s=0.2)  # slow rounds: the run is still going when c comes back
    try:
        readmitted_during_a_run(hub)
    finally:
        hub.stop()


def readmitted_during_a_run(hub):
    wait_until(lambda: all(n.status()["chain"] == ABC for n in hub.nodes.values()), 20, "all three placed")
    c = hub.nodes["hospital-c"]
    wait_until(lambda: c.status()["registration"]["state"] == "registered", 20, "c registered")
    r = hub.nodes["hospital-a"].post("/round/start", json={"rounds": 500}).json()
    assert r["status"] == "started", r
    run_id = r["run_id"]
    wait_until(lambda: c.runner.current_round >= 3, 60, "the run is going")
    assert hub.admin("hospital-c/remove", removed_by="arao").status_code == 200
    wait_until(lambda: c.status()["registration"]["state"] == "refused", 60, "c left the run and is refused")
    assert run_id in c.runner._finished_runs
    assert hub.admin("hospital-c/readmit", readmitted_by="arao").status_code == 200
    joined = wait_until(lambda: [e for e in c.db.events("joined_run") if e["run_id"] == run_id], 60,
                        "c joined the run again")[0]["round_num"]
    # a frozen run (every neighbour told "c's copy of the run ended") never gets past the round c joined at
    wait_until(lambda: min(n.status()["current_round"] for n in hub.nodes.values()) >= joined + 20, 60,
               "all three train on together past the round c rejoined at", 0.3)
    assert {n.status()["run_id"] for n in hub.nodes.values()} == {run_id}
    assert all(n.status()["run_state"] == "running" for n in hub.nodes.values())
    hub.nodes["hospital-a"].post("/round/stop", json={})
