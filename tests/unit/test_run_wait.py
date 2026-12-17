"""R15: a run waits for a hospital that stops answering, and goes on by itself when it is back.

Before R15 a node skipped a silent neighbour after `round_timeout_s` and trained on without it, so a run
of N hospitals silently became a run of N-1 (node/runner.py `_collect`, "continuing without"). Now a round
holds until every neighbour still in the chain has sent its update and taken mine (Runner._hold):

  - pause: the round holds, nothing is degraded, and GET /status names whom the run waits for and since when;
  - resume: it continues by itself when the hospital answers again (a network cut that heals: no round is
    lost or run twice, and the math is exactly the undisturbed chain's), or rejoins from its checkpoint;
  - give up: after `wait_limit_s` of waiting in total the run ends without agreement, reason recorded;
  - remove: the organiser's Remove (a directory-signed document) lets the run go on with the smaller chain,
    recorded on both the directory and the nodes;
  - flapping: a neighbour that drops and returns again and again holds the run each time, and the limit counts
    every wait in the run.

Every node is the production app over real HTTP (chain_harness.py). A network cut is simulated inside the
nodes' own HTTP clients (`Cut`), so a hospital stays up but nobody can reach it, nor it them.
"""

import time

import httpx
import numpy as np
import pytest

from chain_harness import AUTH, DirectoryServer, NodeServer, directory_configs, wait_until, write_configs
from node.engines import build_engine
from node.qgadmm.scheduler import simulate
from node.runner import ENDED_WITHOUT_CONSENSUS
from node.trainer import LocalTrainer

CHAIN = ["hospital-a", "hospital-b", "hospital-c"]
ACTIVE = ("running", "paused")
WAIT_LIMIT = "wait limit"  # node/runner.py WAIT_LIMIT: why a run ended at its wait limit
FAST = {"round_timeout_s": 0.6}  # a missing update is reported as a wait after 0.6 s instead of 6 s


def configs(tmp_path, *, wait_limit_s=600.0, **kw):
    """write_configs, plus the R15 timing keys (a short retry interval and the wait limit)."""
    cfgs = write_configs(tmp_path, CHAIN, **{**FAST, **kw})
    for p in cfgs.values():
        p.write_text(p.read_text().replace("round_pause_s:", f"wait_retry_s: 0.3, wait_limit_s: {wait_limit_s}, "
                                                             "round_pause_s:"))
    return cfgs


class Cut:
    """A network cut around one hospital: its node keeps running, but no request reaches it or leaves it.

    Patched into every node's own HTTP client (the one the round loop, the floods and the probes use)."""

    def __init__(self, nodes, victim):
        self.on = False
        self.victim = victim
        url = nodes[victim].url
        for name, s in nodes.items():
            client = s.runner.client
            send = client.send

            async def cut_send(request, *a, _send=send, _me=name, **kw):
                if self.on and (_me == self.victim or str(request.url).startswith(url)):
                    raise httpx.ConnectError("network cut (test)", request=request)
                return await _send(request, *a, **kw)

            client.send = cut_send


def start(nodes, rounds=300) -> str:
    r = httpx.post(f"{nodes['hospital-a'].url}/round/start", json={"rounds": rounds}, headers=AUTH, timeout=10).json()
    assert r["status"] == "started", r
    return r["run_id"]


def rounds_of(s) -> list[int]:
    return [h["round"] for h in s.metrics()["history"]]


def ended(nodes) -> bool:
    return all(s.status()["run_state"] not in ACTIVE for s in nodes.values())


@pytest.fixture
def chain(tmp_path):
    made = []

    def up(**kw):
        cfgs = configs(tmp_path, **kw)
        nodes = {n: NodeServer(p).start() for n, p in cfgs.items()}
        made.append(nodes)
        return nodes, cfgs

    yield up
    for nodes in made:
        for s in nodes.values():
            s.stop(abrupt=True)


def test_a_silent_neighbour_pauses_the_run_instead_of_being_skipped(chain):
    """The owner's requirement, first half: training pauses, and both sides can see for whom and since when."""
    nodes, _ = chain()
    cut = Cut(nodes, "hospital-b")
    run_id = start(nodes)
    wait_until(lambda: nodes["hospital-b"].runner.current_round >= 4, 60, "round 4")
    before = time.time()
    cut.on = True
    a, c = nodes["hospital-a"], nodes["hospital-c"]
    wait_until(lambda: a.status().get("waiting") and c.status().get("waiting"), 20, "a and c report the wait")
    held = {n: nodes[n].runner.current_round for n in ("hospital-a", "hospital-c")}
    time.sleep(3.0)  # five times round_timeout_s: before R15 a and c had trained on, degraded, by now
    for n in ("hospital-a", "hospital-c"):
        s = nodes[n]
        st = s.status()
        assert s.runner.current_round == held[n], f"{n} trained on without hospital-b"
        assert st["run_id"] == run_id and st["run_state"] == "running"  # still the run in progress, holding
        w = st["waiting"]
        assert w["for"] == ["hospital-b"] and w["neighbours"] == {"hospital-b": "not answering"}, w
        assert before - 1 <= w["since"] <= time.time() and w["round"] == held[n]
        assert w["wait_limit_s"] == 600.0 and w["gives_up_at"] > time.time() + 500
        assert not s.db.events("round_degraded"), f"{n} skipped hospital-b"
        (entered,) = s.db.events("run_waiting")
        assert entered["detail"]["for"] == ["hospital-b"] and entered["round_num"] == held[n]
    assert all(r == list(range(1, len(r) + 1)) for r in (rounds_of(a), rounds_of(c)))


def test_it_resumes_by_itself_when_the_hospital_answers_again_with_nothing_lost(chain):
    """Second half: it continues by itself. A cut that heals loses nothing: no round is degraded, none is run
    twice, and every hospital ends with exactly the model of a chain that was never interrupted."""
    nodes, _ = chain()
    cut = Cut(nodes, "hospital-b")
    start(nodes, rounds=40)
    wait_until(lambda: nodes["hospital-b"].runner.current_round >= 6, 60, "round 6")
    cut.on = True
    wait_until(lambda: all(nodes[n].status().get("waiting") for n in CHAIN), 20, "every hospital waits")
    # hospital-b, cut off, waits for both of its neighbours: each side names the one it cannot reach
    assert nodes["hospital-b"].status()["waiting"]["for"] == ["hospital-a", "hospital-c"]
    time.sleep(2.0)
    cut.on = False
    wait_until(lambda: ended(nodes), 120, "the run finishes", 0.2)
    for n in CHAIN:
        s = nodes[n]
        st = s.status()
        assert st["run_state"] in ("completed", ENDED_WITHOUT_CONSENSUS) and st["waiting"] is None, st
        assert st["run_end"] is None, "a run that resumed did not end at the wait limit"
        assert rounds_of(s) == list(range(1, st["current_round"] + 1)), f"{n} lost or repeated a round"
        assert not s.db.events("round_degraded") and not any(h["degraded"] for h in s.metrics()["history"])
        (resumed,) = s.db.events("run_wait_ended")
        assert resumed["detail"]["outcome"] == "continued" and "answered again" in resumed["detail"]["how"]
        assert resumed["detail"]["waited_s"] >= 2.0
    last = nodes["hospital-a"].status()["current_round"]
    engines = []
    for n in CHAIN:
        cfg = nodes[n].cfg
        t = LocalTrainer(cfg.data_slice, test_fraction=cfg.training.test_fraction, seed=cfg.training.seed,
                         learning_rate=cfg.training.learning_rate, local_epochs=cfg.training.local_epochs)
        engines.append(build_engine(cfg, t))
    simulate(engines, last, stop_on_convergence=False)
    for n, e in zip(CHAIN, engines):
        assert np.array_equal(e.state.theta, nodes[n].engine.state.theta), f"{n}'s model is not the undisturbed one"
        assert np.array_equal(e.state.theta_hat, nodes[n].engine.state.theta_hat), n


def test_a_restarted_hospital_rejoins_from_its_checkpoint_and_the_run_continues(chain):
    """A hospital whose computer restarts: the run holds, and goes on once it rejoins from its checkpoint,
    from the next round (the held round is closed once, never run twice)."""
    nodes, cfgs = chain(rounds=500)
    start(nodes, rounds=500)
    wait_until(lambda: nodes["hospital-b"].runner.current_round >= 12, 60, "round 12")
    nodes["hospital-b"].stop(abrupt=True)
    a, c = nodes["hospital-a"], nodes["hospital-c"]
    wait_until(lambda: a.status().get("waiting") and c.status().get("waiting"), 20, "a and c wait")
    held = {n: nodes[n].runner.current_round for n in ("hospital-a", "hospital-c")}
    time.sleep(2.0)
    assert {n: nodes[n].runner.current_round for n in held} == held, "nobody trained on while hospital-b was down"
    nodes["hospital-b"] = b = NodeServer(cfgs["hospital-b"]).start()
    rejoined = wait_until(lambda: b.db.events("rejoined_from_checkpoint"), 30, "rejoin")[0]["detail"]
    assert rejoined["rejoin_round"] == max(held.values()) + 1
    wait_until(lambda: ended(nodes), 180, "the run finishes after the rejoin", 0.2)
    for n in ("hospital-a", "hospital-c"):
        s = nodes[n]
        assert rounds_of(s) == list(range(1, s.status()["current_round"] + 1)), f"{n} lost or repeated a round"
        degraded = s.db.events("round_degraded")
        # only the held round itself closes without hospital-b's packet: it resumes at the next round
        assert [d["round_num"] for d in degraded] == [held[n]], degraded
        assert "rejoined from its checkpoint" in degraded[0]["detail"]["why"]["hospital-b"]
        (resumed,) = s.db.events("run_wait_ended")
        assert resumed["detail"]["outcome"] == "continued"
    assert rounds_of(b)[0] == rejoined["rejoin_round"]
    assert {s.status()["run_state"] for s in nodes.values()} == {"completed"}, "consensus after the rejoin"


def test_the_run_gives_up_after_the_wait_limit_and_says_why(chain):
    nodes, _ = chain(wait_limit_s=2.5)
    start(nodes)
    wait_until(lambda: nodes["hospital-b"].runner.current_round >= 4, 60, "round 4")
    nodes["hospital-b"].stop(abrupt=True)
    a, c = nodes["hospital-a"], nodes["hospital-c"]
    wait_until(lambda: all(s.status()["run_state"] not in ACTIVE for s in (a, c)), 30, "a and c give up")
    for s in (a, c):
        st = s.status()
        assert st["run_state"] == ENDED_WITHOUT_CONSENSUS and st["waiting"] is None
        assert st["run_end"]["reason"] == WAIT_LIMIT and st["run_end"]["waiting_for"] == ["hospital-b"]
        assert st["run_end"]["waited_s"] >= 2.5
        (end,) = s.db.events("run_ended_without_consensus")
        assert end["detail"]["ended"] == WAIT_LIMIT and end["detail"]["waiting_for"] == ["hospital-b"]
        assert not s.db.events("run_completed")
        assert not s.db.events("round_degraded")


def test_flapping_neighbour_holds_the_run_each_time_and_it_still_finishes(chain):
    nodes, _ = chain()
    cut = Cut(nodes, "hospital-b")
    start(nodes, rounds=60)
    for k in range(3):
        wait_until(lambda: nodes["hospital-a"].runner.current_round >= 4 + 6 * k, 60, f"round {4 + 6 * k}")
        cut.on = True
        # both neighbours of hospital-b must hold before the cut heals, or one of them sees no wait this time
        wait_until(lambda: all(nodes[n].status().get("waiting") for n in ("hospital-a", "hospital-c")), 20,
                   f"wait {k + 1}")
        time.sleep(1.0)
        cut.on = False
        wait_until(lambda: not any(nodes[n].status().get("waiting") for n in ("hospital-a", "hospital-c")), 20,
                   f"resume {k + 1}")
    wait_until(lambda: ended(nodes), 120, "the run finishes", 0.2)
    for n in ("hospital-a", "hospital-c"):
        s = nodes[n]
        assert rounds_of(s) == list(range(1, s.status()["current_round"] + 1)), f"{n} lost or repeated a round"
        assert not s.db.events("round_degraded")
        waits, ends = s.db.events("run_waiting"), s.db.events("run_wait_ended")
        assert len(ends) == 3 and {e["detail"]["outcome"] for e in ends} == {"continued"}
        # hospital-c may also be waiting on hospital-a, which is itself held at the boundary by the cut
        named = {("hospital-b",)} if n == "hospital-a" else {("hospital-b",), ("hospital-a",)}
        assert len({w["detail"]["since"] for w in waits}) == 3 and {tuple(w["detail"]["for"]) for w in waits} <= named, (
            "three waits, each naming a silent neighbour")
        if n == "hospital-a":
            assert {tuple(w["detail"]["for"]) for w in waits} == named
        totals = [e["detail"]["total_waited_s"] for e in ends]
        assert totals == sorted(totals) and totals[0] > 0, "every wait in the run adds to the total"


def test_the_wait_limit_counts_every_wait_in_the_run(chain):
    """A hospital that keeps coming back for a moment cannot hold a run forever: no single wait reaches the limit,
    their total does."""
    nodes, _ = chain(wait_limit_s=3.0)
    cut = Cut(nodes, "hospital-b")
    start(nodes, rounds=300)
    a = nodes["hospital-a"]
    for k in range(10):
        if a.status()["run_state"] not in ACTIVE:
            break
        wait_until(lambda: a.runner.current_round >= 3 + 3 * k or a.status()["run_state"] not in ACTIVE, 60, "rounds")
        cut.on = True
        wait_until(lambda: a.status().get("waiting") or a.status()["run_state"] not in ACTIVE, 20, f"wait {k + 1}")
        time.sleep(1.6)
        cut.on = False
        wait_until(lambda: not a.status().get("waiting"), 20, f"resume {k + 1}")
    st = a.status()
    assert st["run_state"] == ENDED_WITHOUT_CONSENSUS and st["run_end"]["reason"] == WAIT_LIMIT, st
    resumed = a.db.events("run_wait_ended")
    assert len(resumed) >= 1 and all(e["detail"]["waited_s"] < 3.0 for e in resumed)
    assert st["run_end"]["waited_s"] >= 3.0


def test_organiser_pause_during_a_wait_does_not_count_toward_the_limit(chain):
    nodes, _ = chain(wait_limit_s=2.5)
    cut = Cut(nodes, "hospital-b")
    start(nodes)
    a = nodes["hospital-a"]
    wait_until(lambda: a.runner.current_round >= 4, 60, "round 4")
    cut.on = True
    wait_until(lambda: a.status().get("waiting"), 20, "a waits")
    assert a.post("/round/pause", json={}).status_code == 200
    time.sleep(0.6)
    before = a.status()["waiting"]["waited_s"]
    time.sleep(4.0)  # longer than the limit, but paused by the organiser
    st = a.status()
    assert st["run_state"] == "paused" and st["run_end"] is None, st
    assert st["waiting"]["for"] == ["hospital-b"] and st["waiting"]["waited_s"] == before < 2.5
    # (hospital-b, cut off, never heard the pause: its own wait clock runs, as it would for a real dropped hospital)


# -- the organiser removes the member while the run waits (with the directory) -------------------------------

@pytest.fixture
def hub(tmp_path):
    dir_cfg, cfgs = directory_configs(tmp_path, CHAIN, rho=5.0, **FAST)
    for p in cfgs.values():
        p.write_text(p.read_text().replace("round_pause_s:", "wait_retry_s: 0.3, round_pause_s:"))
    dir_cfg.write_text(dir_cfg.read_text() + f"admin_token_file: {tmp_path / 'admin'}\n")
    directory = DirectoryServer(dir_cfg).start()
    nodes = {n: NodeServer(cfgs[n]).start() for n in CHAIN}
    wait_until(lambda: all(s.status()["in_chain"] for s in nodes.values()), 20, "registered")
    yield directory, nodes, (tmp_path / "admin").read_text().strip()
    for s in [*nodes.values(), directory]:
        s.stop(abrupt=True)


def test_organiser_removal_lets_the_waiting_run_continue_with_the_smaller_chain(hub):
    directory, nodes, admin = hub
    r = nodes["hospital-a"].post("/round/start", json={"rounds": 400}).json()
    assert r["status"] == "started", r
    wait_until(lambda: nodes["hospital-b"].runner.current_round >= 5, 60, "round 5")
    nodes["hospital-b"].stop(abrupt=True)
    a, c = nodes["hospital-a"], nodes["hospital-c"]
    wait_until(lambda: a.status().get("waiting") and c.status().get("waiting"), 20, "a and c wait")
    held = a.runner.current_round
    time.sleep(1.5)
    assert a.runner.current_round == held, "nothing goes on before the organiser acts"
    resp = httpx.post(f"{directory.url}/admin/members/hospital-b/remove", json={"removed_by": "organiser"},
                      headers={"Authorization": f"Bearer {admin}"}, verify=directory.verify, timeout=30)
    assert resp.status_code == 200 and resp.json()["removed_from_chain"], resp.text
    wait_until(lambda: a.status()["chain"] == ["hospital-a", "hospital-c"], 60, "a and c bridge")
    wait_until(lambda: all(s.status()["run_state"] not in ACTIVE for s in (a, c)), 240, "the run finishes", 0.3)
    for s in (a, c):
        (ended_wait,) = s.db.events("run_wait_ended")
        d = ended_wait["detail"]
        assert d["outcome"] == "removed" and d["removed"] == ["hospital-b"], d
        assert "was removed by organiser" in d["how"], d["how"]
        assert s.status()["run_state"] == "completed", "the smaller chain agreed"
        # the rounds until the bridge ran without hospital-b, each one saying why
        for deg in s.db.events("round_degraded"):
            assert "scheduled out of the chain by the directory" in deg["detail"]["why"]["hospital-b"]
    removed = [e for e in directory.store.events() if e["event"] == "member_removed"]
    assert removed and removed[0]["detail"]["by"] == "organiser"
