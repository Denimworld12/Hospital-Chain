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
    # each side names the one it cannot reach: a and c name hospital-b; hospital-b, cut off, names whichever of
    # its neighbours it still needs this round (both, or one whose exchange finished just before the cut)
    for n in ("hospital-a", "hospital-c"):
        assert nodes[n].status()["waiting"]["for"] == ["hospital-b"]
    w = nodes["hospital-b"].status()["waiting"]
    assert w["for"] and set(w["for"]) <= {"hospital-a", "hospital-c"}, w
    assert set(w["neighbours"].values()) == {"not answering"}, w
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
        # at least one wait per cut (under load a cut can also show as two short waits), and every one ended by
        # itself when hospital-b answered again
        assert len(ends) >= 3 and {e["detail"]["outcome"] for e in ends} == {"continued"}
        first: dict[float, list[str]] = {}
        for w in waits:  # a wait's later rows only update whom it names (as the chain re-forms after a heal)
            first.setdefault(w["detail"]["since"], w["detail"]["for"])
        assert len(first) == len(ends), "one start per wait"
        # hospital-a names hospital-b; hospital-c may name hospital-a, for which hospital-b, held at the boundary by
        # the cut, still waits itself
        named = [["hospital-b"]] if n == "hospital-a" else [["hospital-b"], ["hospital-a"]]
        assert all(f in named for f in first.values()), f"every wait starts naming a silent hospital: {first}"
        assert ["hospital-b"] in first.values()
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


# -- a reply lost on the way back (review F1) ------------------------------------------------------------------

def lose_one_reply(nodes, sender, receiver, after_round):
    """The next /update from `sender` to `receiver` past `after_round` reaches it and is processed, but the reply is
    lost on the way back (a read error after the server answered): what a real network does now and then."""
    client = nodes[sender].runner.client
    send, url, lost = client.send, nodes[receiver].url, []

    async def lossy(request, *a, **kw):
        resp = await send(request, *a, **kw)
        if (not lost and str(request.url).startswith(f"{url}/update")
                and int(request.headers.get("x-medchain-round", "0")) > after_round):
            lost.append(int(request.headers["x-medchain-round"]))
            raise httpx.ReadError("reply lost (test)", request=request)
        return resp

    client.send = lossy
    return lost


@pytest.mark.parametrize("sender,receiver", [("hospital-a", "hospital-b"), ("hospital-b", "hospital-a")])
def test_a_lost_reply_keeps_both_ends_of_the_edge_in_step(chain, sender, receiver):
    """The resend of a packet the receiver already counted is answered as counted, so both copies of the edge's
    lambda take the same dual step and the run is exactly the undisturbed one."""
    nodes, _ = chain()
    lost = lose_one_reply(nodes, sender, receiver, after_round=5)
    start(nodes, rounds=30)
    wait_until(lambda: ended(nodes), 120, "the run finishes", 0.2)
    assert lost, "no reply was lost"
    a, b = nodes["hospital-a"].engine.state, nodes["hospital-b"].engine.state
    assert np.array_equal(a.lambdas["hospital-b"], b.lambdas["hospital-a"]), "the edge's two lambdas differ"
    for n in CHAIN:
        assert not nodes[n].db.events("round_degraded"), n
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


# -- a refused packet: sender and receiver agree whether the refusal is final (review F3) ------------------------

def test_a_packet_refused_once_without_tls_is_sent_again_and_the_run_goes_on(chain):
    """Without TLS the receiver cannot tell who sent a malformed packet, so it records no final refusal and keeps
    waiting; it says so in its answer, and the sender sends the packet again instead of dropping it. Before, the
    sender dropped it and the receiver waited for it until the wait limit ended the run."""
    nodes, _ = chain(wait_limit_s=4.0)
    client = nodes["hospital-a"].runner.client
    send, url, spoiled = client.send, nodes["hospital-b"].url, []

    async def spoil_once(request, *a, **kw):
        if not spoiled and str(request.url).startswith(f"{url}/update") and \
                int(request.headers.get("x-medchain-round", "0")) > 5:
            spoiled.append(int(request.headers["x-medchain-round"]))
            request.headers["X-MedChain-Dtype"] = "float32"  # refused by b: 400 unsupported dtype
        return await send(request, *a, **kw)

    client.send = spoil_once
    start(nodes, rounds=20)
    wait_until(lambda: ended(nodes), 120, "the run finishes", 0.2)
    assert spoiled
    for n in CHAIN:
        st = nodes[n].status()
        assert st["run_end"] is None and st["run_state"] in ("completed", ENDED_WITHOUT_CONSENSUS), (n, st)
        assert st["current_round"] == 20 or st["run_state"] == "completed", (n, st)
        assert not nodes[n].db.events("round_degraded"), n
    a, b = nodes["hospital-a"].engine.state, nodes["hospital-b"].engine.state
    assert np.array_equal(a.lambdas["hospital-b"], b.lambdas["hospital-a"])


def test_a_checksum_refusal_in_a_node_without_tls_or_signing_is_not_final(chain):
    """In shared-secret-only mode the sender is only a claimed header, so a packet refused for its checksum must not
    stop the round waiting for that neighbour's real packet: the answer carries no X-MedChain-Refused: final, nothing
    is recorded as refused, and the sender's resend lets the run finish."""
    nodes, _ = chain(wait_limit_s=4.0)
    client = nodes["hospital-a"].runner.client
    send, url, answers = client.send, nodes["hospital-b"].url, []

    async def spoil_checksum_once(request, *a, **kw):
        spoil = not answers and str(request.url).startswith(f"{url}/update") and \
            int(request.headers.get("x-medchain-round", "0")) > 5
        if spoil:
            request.headers["X-MedChain-Checksum"] = "0" * 64
        resp = await send(request, *a, **kw)
        if spoil:
            answers.append((resp.status_code, resp.headers.get("x-medchain-refused"),
                            set(nodes["hospital-b"].runner._refused)))
        return resp

    client.send = spoil_checksum_once
    start(nodes, rounds=20)
    wait_until(lambda: ended(nodes), 120, "the run finishes", 0.2)
    assert answers == [(400, None, set())], answers
    for n in CHAIN:
        st = nodes[n].status()
        assert st["run_end"] is None and st["run_state"] in ("completed", ENDED_WITHOUT_CONSENSUS), (n, st)
        assert not nodes[n].db.events("round_degraded"), n


# -- no neighbour ends my run by what it says (review F5) --------------------------------------------------------

def test_a_neighbour_that_says_it_gave_up_cannot_end_the_others_runs(chain):
    """Hospital-b ends its own copy of the run as if at its wait limit, though nobody was waiting (a bug, or a
    hostile hospital). Before, a and c ended within a tenth of a second, recorded as their own wait limit with 0 s
    waited. Now b is a member they wait for, named with what it said, and their runs end only at their own wait
    limit, with that true reason and the time they really waited."""
    from node.runner import WaitLimitReached

    nodes, _ = chain(wait_limit_s=3.0)
    b = nodes["hospital-b"].runner
    hold = b._hold

    async def claims_wait_limit(run_id, r, **kw):
        if r >= 5:
            raise WaitLimitReached(b._limit_detail(r, "said so (test)"))
        return await hold(run_id, r, **kw)

    b._hold = claims_wait_limit
    start(nodes)
    wait_until(lambda: nodes["hospital-b"].status()["run_state"] == ENDED_WITHOUT_CONSENSUS, 60, "b ends its copy")
    t0 = time.time()
    a, c = nodes["hospital-a"], nodes["hospital-c"]
    wait_until(lambda: a.status().get("waiting") and c.status().get("waiting"), 20, "a and c wait for b")
    time.sleep(1.0)
    for s in (a, c):
        st = s.status()
        assert st["run_state"] == "running", f"{s.runner.cfg.node_id} ended because hospital-b said so"
        assert st["waiting"]["for"] == ["hospital-b"]
        assert "wait limit" in st["waiting"]["neighbours"]["hospital-b"], st["waiting"]
    wait_until(lambda: ended(nodes), 30, "a and c end at their own limit")
    for s in (a, c):
        st = s.status()
        assert st["run_state"] == ENDED_WITHOUT_CONSENSUS and st["run_end"]["reason"] == WAIT_LIMIT
        assert st["run_end"]["waited_s"] >= 3.0 and st["run_end"]["waiting_for"] == ["hospital-b"], st["run_end"]
        assert "hospital-b ended" not in str(st["run_end"])
    assert time.time() - t0 >= 2.0


# -- gossip: a restarted hospital rejoins (review F4) ------------------------------------------------------------

def test_a_restarted_gossip_hospital_rejoins_and_the_run_finishes(chain):
    """The gossip baseline keeps no checkpoint. Before, a restarted gossip hospital never came back, and its
    neighbours waited until the wait limit ended the run. Now it rejoins at the round they hold, with a fresh
    local model, and the run finishes with every round run once."""
    nodes, cfgs = chain(engine="gossip", wait_limit_s=60.0)
    start(nodes, rounds=40)
    wait_until(lambda: nodes["hospital-b"].runner.current_round >= 4, 60, "round 4")
    nodes["hospital-b"].stop(abrupt=True)
    a, c = nodes["hospital-a"], nodes["hospital-c"]
    wait_until(lambda: a.status().get("waiting") and c.status().get("waiting"), 20, "a and c wait")
    held = {n: nodes[n].runner.current_round for n in ("hospital-a", "hospital-c")}
    nodes["hospital-b"] = b = NodeServer(cfgs["hospital-b"]).start()
    (rejoined,) = wait_until(lambda: b.db.events("rejoined_run"), 30, "b rejoins")
    assert rejoined["detail"]["rejoin_round"] == min(held.values())
    wait_until(lambda: ended(nodes), 120, "the run finishes after the rejoin", 0.2)
    assert {s.status()["run_state"] for s in nodes.values()} == {"completed"}
    for n in ("hospital-a", "hospital-c"):
        s = nodes[n]
        assert rounds_of(s) == list(range(1, 41)), f"{n} lost or repeated a round"
        assert not s.db.events("round_degraded")
        assert [e["detail"]["outcome"] for e in s.db.events("run_wait_ended")] == ["continued"]
    assert rounds_of(b) == list(range(min(held.values()), 41))


def test_a_gossip_hospital_that_dies_after_taking_its_neighbours_updates_rejoins_without_a_deadlock(chain):
    """Hospital-b dies while it trains, after it has taken a's and c's updates for that round (training runs in a
    worker thread, so its server keeps answering). Those updates went to the old process, and a and c counted them
    as delivered, so they never send them again. Before, the restarted b waited for them while a and c waited for
    b's next round, and all three ended at the wait limit. Now b does not wait for an update from a round its
    neighbour had already reached when b rejoined: its own update closes that round, and the run finishes."""
    import threading

    nodes, cfgs = chain(engine="gossip", wait_limit_s=30.0)
    start(nodes, rounds=30)
    b = nodes["hospital-b"]
    wait_until(lambda: b.runner.current_round >= 4, 60, "round 4")
    gate, train = threading.Event(), b.engine.train_round

    def slow(r):  # a slow laptop: it trains far longer than its neighbours wait for it
        gate.wait(60)
        return train(r)

    b.engine.train_round = slow
    a, c = nodes["hospital-a"], nodes["hospital-c"]
    wait_until(lambda: all(s.status().get("waiting") and not s.runner._undelivered for s in (a, c)), 20,
               "a and c have delivered their round to b and wait for b's")
    held = {n: nodes[n].runner.current_round for n in ("hospital-a", "hospital-c")}
    assert b.runner.current_round == min(held.values()), "b dies in the round a and c hold"
    b.stop(abrupt=True)
    gate.set()
    nodes["hospital-b"] = b = NodeServer(cfgs["hospital-b"]).start()
    (rejoined,) = wait_until(lambda: b.db.events("rejoined_run"), 30, "b rejoins")
    assert rejoined["detail"]["rejoin_round"] == min(held.values())
    wait_until(lambda: ended(nodes), 25, "the run finishes after the rejoin (no deadlock until the wait limit)", 0.2)
    for n in CHAIN:
        st = nodes[n].status()
        assert st["run_state"] == "completed" and st["run_end"] is None, (n, st)
    for n in ("hospital-a", "hospital-c"):
        s = nodes[n]
        assert rounds_of(s) == list(range(1, 31)), f"{n} lost or repeated a round"
        assert not s.db.events("round_degraded")
    assert rounds_of(b) == list(range(min(held.values()), 31))


# -- the hub's give-up time stays current (review F7) ------------------------------------------------------------

def test_after_an_organiser_pause_the_hub_sees_the_later_give_up_time(chain):
    """The hub sees a wait only through the run_waiting rows. An organiser pause during a wait moves the give-up
    time later (paused time does not count); the node reports the new time once it runs again, so the newest row
    agrees with GET /status. Before, the hub kept the first row's earlier time for the rest of the wait."""
    nodes, _ = chain()
    cut = Cut(nodes, "hospital-b")
    start(nodes)
    a = nodes["hospital-a"]
    wait_until(lambda: a.runner.current_round >= 4, 60, "round 4")
    cut.on = True
    wait_until(lambda: a.status().get("waiting"), 20, "a waits")
    first = a.db.events("run_waiting")[-1]["detail"]["gives_up_at"]
    assert a.post("/round/pause", json={}).status_code == 200
    time.sleep(7.0)
    assert a.post("/round/resume", json={}).status_code == 200
    wait_until(lambda: a.db.events("run_waiting")[-1]["detail"]["gives_up_at"] > first + 5, 10,
               "a reports the later give-up time")
    newest = a.db.events("run_waiting")[-1]["detail"]
    assert abs(newest["gives_up_at"] - a.status()["waiting"]["gives_up_at"]) < 2.0
    assert newest["for"] == ["hospital-b"] and newest["since"] == a.status()["waiting"]["since"]
