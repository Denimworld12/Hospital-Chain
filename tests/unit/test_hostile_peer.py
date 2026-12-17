"""A buggy or hostile neighbour: bad packets must not break or steer the others, a stop it proposes must not
end their runs, and it cannot park unbounded bodies on them.

Engine-level cases build one victim engine next to a neighbour called "evil"; the live cases run the
production node apps over real HTTP (chain_harness.py) with one node's outgoing packets or run state tampered.
"""

import math
import struct

import httpx
import numpy as np
import pytest

from chain_harness import AUTH, NodeServer, wait_until, write_configs
from node import wire
from node.engine import NeighborUpdate
from node.qgadmm import quantizer as qz
from node.qgadmm import engine as qengine
from node.qgadmm.engine import QGADMMEngine, fingerprint
from node.qgadmm.scheduler import CONVERGED_STREAK
from node.qgadmm.state import ChainPosition
from node.trainer import LocalTrainer
from test_qgadmm import SLICES

D = 16
NAN = float("nan")


def victim(bits=4):
    t = LocalTrainer(SLICES / "hospital-a.csv", test_fraction=0.25, seed=7, learning_rate=0.005, local_epochs=2)
    return QGADMMEngine(t.X_train, t.y_train, t.X_test, t.y_test, position=ChainPosition(("hospital-a", "evil"),
                        "hospital-a"), rho=1.0, alpha=1.0, bits=bits, local_epochs=5, lr=0.05, seed=7)


def full_precision(R, delta) -> bytes:
    return struct.pack("<If", qz.FULL_PRECISION_BITS, R) + np.asarray(delta, dtype="<f4").tobytes()


def evil_update(engine, body, seq=1, produces=None) -> NeighborUpdate:
    mirror = engine.state.mirrors["evil"]
    return NeighborUpdate("evil", 1, body, wire.checksum(body), "qgadmm-packet", seq, fingerprint(mirror), produces)


# -- the quantizer refuses what no honest neighbour sends ---------------------------------------------------


@pytest.mark.parametrize("body, why", [
    (full_precision(1.0, np.full(D, NAN)), "non-finite"),
    (full_precision(1.0, np.full(D, np.inf)), "non-finite"),
    (full_precision(1.0, np.full(D, 5.0)), "outside its range"),
    (struct.pack("<If", 2, NAN) + bytes(math.ceil(2 * D / 8)), "invalid range"),
    (struct.pack("<If", 4, 1.0) + bytes(math.ceil(4 * D / 8)), "this node runs b=2"),
    (struct.pack("<If", 2, 1e6) + bytes(math.ceil(2 * D / 8)), "above the per-round cap"),
], ids=["nan-delta", "inf-delta", "delta-above-R", "nan-R", "wrong-bit-width", "R-above-cap"])
def test_decode_refuses_non_finite_out_of_range_and_foreign_width_packets(body, why):
    bits = qz.FULL_PRECISION_BITS if why in ("non-finite", "outside its range") else 2
    with pytest.raises(ValueError, match=why):
        qz.decode(body, D, bits=bits, max_range=10.0)


def test_decode_still_takes_every_honest_packet():
    rng = np.random.default_rng(0)
    for b in (2, 4, 8, qz.FULL_PRECISION_BITS):
        for block in (None, 4):
            pkt = qz.quantize(rng.normal(size=D), np.zeros(D), b, rng, block)
            back = qz.decode(qz.encode(pkt), D, bits=b, max_range=pkt.R)
            np.testing.assert_array_equal(qz.reconstruct(np.zeros(D), back), qz.reconstruct(np.zeros(D), pkt))


# -- the engine: refused, never folded, never raised ---------------------------------------------------------


def test_a_nan_packet_is_refused_and_the_victims_model_stays_finite():
    """The scout's repro: a b=4 victim used to accept a b=32 all-NaN packet and train itself into NaN."""
    v = victim(bits=4)
    before = v.state.mirrors["evil"].copy()
    assert v.check_update(full_precision(1.0, np.full(v.d, NAN)))
    res = v.apply_neighbor_update([evil_update(v, full_precision(1.0, np.full(v.d, NAN)))])
    assert res.applied == () and res.resync == ("evil",) and res.rejected[0][0] == "evil"
    np.testing.assert_array_equal(v.state.mirrors["evil"], before)
    v.train_round(1)
    assert np.all(np.isfinite(v.state.theta)) and math.isfinite(v.evaluate().loss)
    qz.decode(v.package_update(1).body, v.d, bits=4, max_range=v.max_range)  # and it can still talk to others


def test_a_malformed_buffered_packet_does_not_raise_into_the_round_loop():
    v = victim(bits=2)
    body = struct.pack("<If", 2, NAN) + bytes(math.ceil(2 * v.d / 8))
    assert not v.applies_cleanly("evil", [evil_update(v, body)])
    res = v.apply_neighbor_update([evil_update(v, body)])  # used to raise "packet has invalid range R=nan"
    assert res.resync == ("evil",) and "invalid range" in res.rejected[0][1]


def test_a_one_shot_jump_above_the_per_round_cap_is_refused():
    """The scout held its claimed model at +1e6; one such packet must not move the victim's mirror at all.

    (This stops one-shot jumps only. A neighbour ramping its claim by up to the cap each round is the documented
    steering limit: see test_steering_in_cap_steps_is_a_documented_limit.)"""
    v = victim(bits=qz.FULL_PRECISION_BITS)
    huge = full_precision(1e6, np.full(v.d, 1e6))
    assert "above the per-round cap" in v.check_update(huge)
    assert v.apply_neighbor_update([evil_update(v, huge)]).rejected
    assert not v.state.mirrors["evil"].any()
    honest = full_precision(0.25, np.full(v.d, 0.25))  # a normal step is still taken
    assert v.check_update(honest) is None and v.apply_neighbor_update([evil_update(v, honest)]).applied == ("evil",)


def test_a_mirror_pushed_out_of_bounds_step_by_step_is_refused():
    v = victim(bits=qz.FULL_PRECISION_BITS)
    v.state.mirrors["evil"] = np.full(v.d, qengine.MAX_ABS_THETA - 1.0)
    step = full_precision(10.0, np.full(v.d, 10.0))
    assert v.check_update(step) is None  # in range on its own...
    res = v.apply_neighbor_update([evil_update(v, step)])
    assert res.rejected and "above the cap" in res.rejected[0][1]  # ...but not the mirror it would produce


def test_snapshots_must_be_finite_and_bounded():
    z = np.zeros(D)
    qengine.check_snapshot({"theta_hat": z, "mirror": z, "lambda": z})
    for key, bad in (("theta_hat", np.full(D, NAN)), ("mirror", np.full(D, np.inf)), ("lambda", np.full(D, 1e12))):
        with pytest.raises(ValueError, match=key):
            qengine.check_snapshot({"theta_hat": z, "mirror": z, "lambda": z} | {key: bad})


def test_a_primal_step_that_goes_non_finite_is_undone():
    v = victim(bits=2)
    v.train_round(1)
    good = v.state.theta.copy()
    v.state.lambdas["evil"] = np.full(v.d, NAN)  # however it got there
    out = v.train_round(2)
    assert out.rolled_back and np.array_equal(v.state.theta, good)


# -- live: a three-hospital TLS chain a - evil - c -----------------------------------------------------------


def run_chain(tmp_path, chain, rounds, tamper):
    cfgs = write_configs(tmp_path, chain, secure=True, rounds=rounds)
    nodes = {n: NodeServer(p).start() for n, p in cfgs.items()}
    tamper(nodes)  # before any run starts
    return nodes


def test_one_signed_nan_range_packet_no_longer_fails_the_neighbours_runs(tmp_path):
    """Live repro: evil sends one validly signed packet with header R=NaN at round 3."""
    chain = ["hospital-a", "evil", "hospital-c"]

    def tamper(nodes):
        evil = nodes["evil"].engine
        package = evil.package_update

        def poisoned(r):
            pkg = package(r)
            if r != 3:
                return pkg
            body = struct.pack("<If", 2, NAN) + pkg.body[qz.HEADER_BYTES:]
            return type(pkg)(**{**pkg.__dict__, "body": body, "checksum": wire.checksum(body)})

        evil.package_update = poisoned

    nodes = run_chain(tmp_path, chain, 8, tamper)
    try:
        assert nodes["hospital-a"].post("/round/start", json={"rounds": 8}).json()["status"] == "started"
        wait_until(lambda: all(s.status()["run_state"] not in ("running", "paused") for s in nodes.values()), 120,
                   "the run ends", 0.2)
        for n in ("hospital-a", "hospital-c"):
            s = nodes[n]
            assert s.status()["run_state"] == "ended_without_consensus" and s.status()["current_round"] == 8, n
            assert not s.db.events("run_failed"), n
            assert np.all(np.isfinite(s.engine.state.theta)), n
            rejected = [e for e in s.db.events("update_rejected") if e["sender"] == "evil"]
            assert rejected and "invalid range" in rejected[0]["detail"]["reason"], n
    finally:
        for s in nodes.values():
            s.stop()


# -- live: a forged stop -------------------------------------------------------------------------------------


def test_a_forged_stop_proposal_does_not_end_anyone_elses_run(tmp_path):
    """Live repro: a - b - evil - d, evil sets stop_at = 2 when the run starts. Hospital-a, two hops away,
    used to finish at round 2 of 60, far from consensus, logged as an ordinary run_completed."""
    chain = ["hospital-a", "hospital-b", "evil", "hospital-d"]

    def tamper(nodes):
        runner = nodes["evil"].runner
        reset = runner._reset_run_state

        def forge(*a, **kw):
            reset(*a, **kw)
            runner.stop_at = 2

        runner._reset_run_state = forge

    rounds = 8
    nodes = run_chain(tmp_path, chain, rounds, tamper)
    try:
        assert nodes["hospital-a"].post("/round/start", json={"rounds": rounds}).json()["status"] == "started"
        honest = [nodes[n] for n in ("hospital-a", "hospital-b", "hospital-d")]
        wait_until(lambda: all(s.status()["run_state"] not in ("running", "paused") for s in honest), 120,
                   "the honest hospitals finish", 0.2)
        for s in honest:
            st = s.status()
            assert st["run_state"] == "ended_without_consensus" and st["current_round"] == rounds, (s.cfg.node_id, st)
            assert not s.db.events("run_completed"), s.cfg.node_id
            done = wait_until(lambda s=s: s.db.events("run_ended_without_consensus"), 5, "no-consensus audit")[-1]["detail"]
            # it ran out of rounds without consensus, and says so
            assert done["converged"] is False and done["ended"] == "round limit", (s.cfg.node_id, done)
            assert not s.db.events("stop_accepted"), s.cfg.node_id
    finally:
        for s in nodes.values():
            s.stop()


# -- /update bodies are bounded ------------------------------------------------------------------------------


@pytest.fixture
def pair(tmp_path):
    cfgs = write_configs(tmp_path, ["hospital-a", "hospital-b"])
    nodes = {n: NodeServer(p).start() for n, p in cfgs.items()}
    yield nodes
    for s in nodes.values():
        s.stop()


def post_update(node, body, round_num=1, run_id="r", **kw):
    return httpx.post(f"{node.url}/update", content=body, timeout=10, headers={
        **AUTH, wire.H_SENDER: "hospital-b", wire.H_RUN: run_id, wire.H_ROUND: str(round_num),
        wire.H_CHECKSUM: wire.checksum(body) if isinstance(body, bytes) else "", wire.H_DTYPE: "qgadmm-packet",
        wire.H_MODEL: node.engine.spec_hash, wire.H_SEQ: "1"}, **kw)


def test_an_oversized_update_body_is_refused_unread(pair):
    a = pair["hospital-a"]
    limit = a.engine.max_update_bytes
    r = post_update(a, bytes(limit + 1))
    assert r.status_code == 413
    # no Content-Length to go by (chunked): cut off while streaming, never buffered whole
    r = post_update(a, (bytes(64 * 1024) for _ in range(64)))
    assert r.status_code == 413
    assert not a.runner._inbox


def test_a_malformed_update_is_refused_before_it_is_buffered(pair):
    a = pair["hospital-a"]
    bad = struct.pack("<If", 2, NAN) + bytes(math.ceil(2 * a.engine.d / 8))
    r = post_update(a, bad)
    assert r.status_code == 400 and "invalid range" in r.json()["detail"]
    assert not a.runner._inbox
    assert post_update(a, struct.pack("<If", 2, 0.0)).status_code == 200  # a well-formed no-change packet is taken


def test_packets_far_ahead_of_the_current_round_are_not_kept(pair):
    a = pair["hospital-a"]
    run_id = a.post("/round/start", json={"rounds": 400}).json()["run_id"]
    try:
        wait_until(lambda: a.runner.current_round >= 1, 30, "round 1")
        assert a.post("/round/pause", json={}).json()["status"] == "paused"
        far = a.runner.current_round + 10_000
        r = post_update(a, struct.pack("<If", 2, 0.0), round_num=far, run_id=run_id)
        assert r.status_code == 200 and r.json()["on_time"] is False
        assert (run_id, far) not in a.runner._inbox
    finally:
        a.post("/round/stop", json={})


def gossip_runner(tmp_path):
    from node.config import load_config
    from node.db import NullDatabase
    from node.runner import Runner
    from node.writer import DbWriter

    cfg = load_config(write_configs(tmp_path, ["hospital-a", "hospital-b"])["hospital-a"])
    return Runner(cfg, engine=None, db=DbWriter(NullDatabase()), client=None)


def far_update(round_num):
    return NeighborUpdate("hospital-b", round_num, b"x", wire.checksum(b"x"), "qgadmm-packet", 1, "", None)


def test_the_gossip_baseline_refuses_rounds_far_ahead_but_takes_nearby_ones(tmp_path):
    import asyncio

    r = gossip_runner(tmp_path)
    r.state, r.run_id, r.current_round = "running", "run-1", 5
    reach = r.current_round + len(r.membership.chain) + r.AHEAD_ROUNDS
    res = asyncio.run(r.receive("run-1", far_update(reach + 1)))
    assert res["on_time"] is False and ("run-1", reach + 1) not in r._inbox
    asyncio.run(r.receive("run-1", far_update(reach)))
    assert ("run-1", reach) in r._inbox


def test_rounds_far_ahead_are_refused_for_another_run_and_while_idle(tmp_path):
    import asyncio

    r = gossip_runner(tmp_path)
    limit = len(r.membership.chain) + r.AHEAD_ROUNDS
    for state, run_id in (("idle", None), ("running", "run-1")):
        r.state, r.run_id = state, run_id
        asyncio.run(r.receive("other-run", far_update(limit + 1)))
        assert ("other-run", limit + 1) not in r._inbox, state
        asyncio.run(r.receive("other-run", far_update(1)))  # an honest first round, before the start flood arrives
        assert ("other-run", 1) in r._inbox, state


# -- steering within the caps: the documented limit --------------------------------------------------------


def test_steering_in_cap_steps_is_a_documented_limit():
    """A neighbour that ramps its claimed model by up to the per-round cap is never refused, and it does bias
    the victim: the caps stop jumps and runaway values, not steering (README: "Steering within the caps").
    If this test starts failing because ramped packets are refused, robust aggregation has landed: update the
    README and this test."""
    def run(target):
        v = victim(bits=qz.FULL_PRECISION_BITS)
        rejected = 0
        for r in range(1, 21):
            mirror = v.state.mirrors["evil"]
            step_to = mirror + np.clip(target - mirror, -0.999 * v.max_range, 0.999 * v.max_range)
            pkt = qz.quantize(step_to, mirror, qz.FULL_PRECISION_BITS, np.random.default_rng(r))
            body = qz.encode(pkt)
            rejected += v.check_update(body) is not None
            res = v.apply_neighbor_update([evil_update(v, body, seq=r,
                                                       produces=fingerprint(qz.reconstruct(mirror, pkt)))])
            rejected += len(res.rejected)
            v.train_round(r)
            v.package_update(r)
            v.dual_update({"evil"})
        return rejected, v.evaluate().loss

    honest = run(np.zeros(1))
    steered = run(np.full(1, 1e3))
    assert honest[0] == steered[0] == 0  # every ramped packet is valid
    assert steered[1] > 3 * honest[1]  # ...and it still drags the victim's model


# -- the stop gate and residual gossip, driven on the scheduler's own state ---------------------------------


CHAIN4 = ["hospital-a", "hospital-b", "hospital-c", "hospital-d"]


def scheduler(tmp_path, node, client=None, config=None):
    """A ChainRoundScheduler for `node`, built like node/main.py does, with no server and a recording database
    (`config`: an existing node YAML; default a fresh 4-hospital static chain)."""
    from chain_harness import RecordingDatabase
    from node.config import load_config
    from node.engines import build_engine, build_runner

    cfg = load_config(config or write_configs(tmp_path, CHAIN4)[node])
    t = cfg.training
    trainer = LocalTrainer(cfg.data_slice, test_fraction=t.test_fraction, seed=t.seed,
                           learning_rate=t.learning_rate, local_epochs=t.local_epochs)
    return build_runner(cfg, build_engine(cfg, trainer), RecordingDatabase(), client)


def view(rounds: dict) -> dict:
    import json

    return {wire.H_VIEW: json.dumps({str(r): edges for r, edges in rounds.items()})}


def test_gossip_about_my_own_edges_is_ignored(tmp_path):
    b = scheduler(tmp_path, "hospital-b")
    b._absorb(view({3: {"hospital-a|hospital-b": 0.0, "hospital-b|hospital-c": 0.0, "hospital-c|hospital-d": 0.5}}),
              "hospital-a")
    assert b.view[3] == {"hospital-c|hospital-d": 0.5}


def test_an_edges_endpoint_beats_a_relayed_copy(tmp_path):
    b = scheduler(tmp_path, "hospital-b")
    b._absorb(view({3: {"hospital-c|hospital-d": 1e-9}}), "hospital-a")  # relayed by a, who does not own c|d
    b._absorb(view({3: {"hospital-c|hospital-d": 0.25}}), "hospital-c")  # c is an endpoint of c|d
    assert b.view[3]["hospital-c|hospital-d"] == 0.25
    b._absorb(view({3: {"hospital-c|hospital-d": 1e-9}}), "hospital-a")  # and a later relayed copy does not win
    assert b.view[3]["hospital-c|hospital-d"] == 0.25


def finish(s, r, completed):
    import asyncio

    from node.engine import LocalRoundResult

    asyncio.run(s._finish_round("run-1", r, LocalRoundResult(r, 0.5, 10), set(completed), 0, []))


def test_no_stop_from_stale_edges_even_when_the_whole_view_looks_converged(tmp_path):
    """Every residual reads 0 (all mirrors start equal) but no exchange completed: no consensus, no stop."""
    a = scheduler(tmp_path, "hospital-a")
    a.state, a.run_id = "running", "run-1"
    for r in (1, 2, 3, 4):
        a._absorb(view({r: {"hospital-b|hospital-c": 0.0, "hospital-c|hospital-d": 0.0}}), "hospital-b")
        finish(a, r, completed=())
    assert a.stop_at is None and a.converged_round is None
    assert all("hospital-a|hospital-b" not in a.view[r] for r in (1, 2, 3, 4))  # a stale own edge never counts
    for r in (5, 6, 7):  # the same view with the exchange completing: now it is real consensus
        a._absorb(view({r: {"hospital-b|hospital-c": 0.0, "hospital-c|hospital-d": 0.0}}), "hospital-b")
        finish(a, r, completed={"hospital-b"})
    assert a.converged_round == 7 and a.stop_at == 7 + len(CHAIN4) + 1 + CONVERGED_STREAK


def test_an_offer_needs_my_own_consensus_and_a_stale_one_is_dropped(tmp_path):
    a = scheduler(tmp_path, "hospital-a")
    a.state, a.run_id = "running", "run-1"
    a._offer_stop(2)
    for r in (1, 2, 3):  # my own edge converges, but I never see the rest of the chain: no consensus of my own
        finish(a, r, completed={"hospital-b"})
    assert all(a.view[r]["hospital-a|hospital-b"] < 1e-3 for r in (1, 2, 3)) and a.converged_round is None
    assert a.stop_at is None and a._stop_offer is None  # the round-2 offer went by and was dropped, not adopted
    a.current_round = 3
    a._offer_stop(20)
    finish(a, 4, completed={"hospital-b"})
    assert a.stop_at is None and a._stop_offer == 20  # still waiting for consensus I detected myself


def test_a_noisy_own_edge_and_a_lagging_view_still_reach_the_agreed_stop(tmp_path):
    """Live-stack regression: at the noise floor my own edge pops above epsilon every 4th round, and the rest of
    the chain's residuals reach me one round late (with the neighbour's next packet). A separate "my own last 3
    rounds" window next to the lagged view window never passed in the same round, so an honest hospital refused
    every agreed stop and ran alone to the round limit. One aligned window detects consensus and adopts it."""
    a = scheduler(tmp_path, "hospital-a")
    a.state, a.run_id = "running", "run-1"
    own = {r: (1.5e-3 if r % 4 == 0 else 5e-4) for r in range(1, 13)}
    current = {}
    a.engine.residuals = lambda: {"hospital-a|hospital-b": own[current["r"]]}
    a._offer_stop(10)  # hospital-c detected consensus and proposed round 10
    for r in range(1, 13):
        current["r"] = r
        if r > 1:  # b's packet for round r carries the chain's residuals of round r - 1
            a._absorb(view({r - 1: {"hospital-b|hospital-c": 5e-4, "hospital-c|hospital-d": 5e-4}}), "hospital-b")
        a.current_round = r
        finish(a, r, completed={"hospital-b"})
        if a.stop_at is not None and r >= a.stop_at:
            break
    assert a.converged_round == 3  # rounds 1-3: every edge known, fresh and below epsilon
    assert a.stop_at == 10 and a.db.events("stop_accepted")  # the agreed round, not a split finish


def test_the_earliest_pending_offer_is_kept(tmp_path):
    """Offers arrive from both sides on different rounds: the earliest is the agreed one; a later one (from a
    relay or a hostile neighbour) never pushes it back."""
    b = scheduler(tmp_path, "hospital-b")
    b.state, b.run_id, b.current_round = "running", "run-1", 3
    for r in (30, 20, 25):
        b._offer_stop(r)
    assert b._stop_offer == 20


def test_a_chain_change_drops_a_pending_stop_offer(tmp_path):
    from node.membership import Membership

    b = scheduler(tmp_path, "hospital-b")
    b.state, b.run_id, b.current_round = "running", "run-1", 4
    b._offer_stop(40)
    doc = b.membership
    smaller = Membership(epoch=doc.epoch + 1, chain=tuple(CHAIN4[:3]), members=dict(doc.members), reason="d left")
    b._apply_membership(smaller, 5)
    assert b._stop_offer is None and b.stop_at is None


def test_a_chain_change_clears_the_latched_consensus_and_it_must_be_earned_again(tmp_path):
    """converged_round latches for the membership epoch only: kept across a chain change, a node would never
    re-detect (the proposer runs only while it is unset) and would adopt any offer on the new chain unseen."""
    from node.membership import Membership

    b = scheduler(tmp_path, "hospital-b")
    b.state, b.run_id = "running", "run-1"
    for r in (1, 2, 3):  # every edge fresh and below epsilon: consensus on a-b-c-d
        b._absorb(view({r: {"hospital-c|hospital-d": 0.0}}), "hospital-c")
        b.current_round = r
        finish(b, r, completed={"hospital-a", "hospital-c"})
    assert b.converged_round == 3 and b.stop_at is not None
    doc = b.membership
    smaller = Membership(epoch=doc.epoch + 1, chain=tuple(CHAIN4[:3]), members=dict(doc.members), reason="d left")
    b._apply_membership(smaller, 4)
    assert b.converged_round is None and b.stop_at is None
    b.current_round = 4
    b._offer_stop(30)
    finish(b, 4, completed={"hospital-a", "hospital-c"})  # one fresh round on the new chain is not a streak
    assert b.stop_at is None and b._stop_offer == 30 and b.converged_round is None


def test_rounds_from_before_the_current_chain_never_count_toward_consensus(tmp_path):
    a = scheduler(tmp_path, "hospital-a")
    a.state, a.run_id = "running", "run-1"
    settled = {"hospital-a|hospital-b": 0.0, "hospital-b|hospital-c": 0.0, "hospital-c|hospital-d": 0.0}
    a.view = {r: dict(settled) for r in (2, 3, 4)}  # a converged streak, run on the old chain
    a.epoch_start_round = 5
    assert not a._detect_consensus() and a.converged_round is None
    a.current_round = 5
    finish(a, 5, completed=())  # nothing fresh on the new chain yet
    assert a.converged_round is None and a.stop_at is None


def test_a_joiner_takes_a_neighbours_stop_as_an_offer_not_as_its_own_stop(tmp_path):
    import asyncio

    d = scheduler(tmp_path, "hospital-d")

    async def no_snapshot(*a, **kw):
        return None

    d._fetch_snapshot = no_snapshot
    asyncio.run(d._prepare_join({"hospital-c": {"stop_at": 9, "current_round": 4}}))
    assert d.stop_at is None and d._stop_offer == 9  # a hostile /status cannot end the joiner's run


def test_a_rejoiner_takes_a_neighbours_stop_as_an_offer_not_as_its_own_stop(tmp_path):
    import asyncio

    class Status:
        def json(self):
            return {"run_id": "run-1", "run_state": "running", "current_round": 6, "total_rounds": 50,
                    "stop_at": 12}

    class Client:
        async def get(self, url):
            return Status()

    b = scheduler(tmp_path, "hospital-b", client=Client())
    b.engine.state.run_id, b.engine.state.round_no = "run-1", 5
    b.engine.restore = lambda path: True
    b.engine.relink = lambda pos: (set(), set())
    b.engine.adopt_rejoin = lambda snaps: None
    b.launch = lambda: None

    async def no_snapshot(*a, **kw):
        return None

    b._fetch_snapshot = no_snapshot
    assert asyncio.run(b.rejoin(attempts=1, delay_s=0)) == "rejoined"
    assert b.stop_at is None and b._stop_offer == 12


def test_an_offer_i_have_not_verified_is_still_relayed_so_the_chain_stops_together(tmp_path):
    """Each receiver verifies a stop itself, so an unverified offer is passed on: honest neighbours that have
    detected consensus need the agreed round to stop on the same round, not a round later."""
    import asyncio
    from types import SimpleNamespace

    b = scheduler(tmp_path, "hospital-b")
    b.state, b.run_id, b.current_round = "running", "run-1", 3
    b._offer_stop(20)
    b.engine.package_update = lambda r: SimpleNamespace(seq=r, base=None, produces=None)
    sent = []

    async def post(n, pkg, run_id, r, extra):
        sent.append((n.id, extra.get(wire.H_STOP)))
        return n, True, True

    b._post_update = post
    asyncio.run(b._send_all("run-1", 3))
    assert b.stop_at is None and sorted(sent) == [("hospital-a", "20"), ("hospital-c", "20")]


def test_a_snapshot_with_non_finite_values_is_refused_on_resync(tmp_path):
    import asyncio

    cfgs = write_configs(tmp_path, ["hospital-a", "hospital-b"])
    b = NodeServer(cfgs["hospital-b"]).start()
    try:
        serve = b.engine.snapshot_for
        b.engine.snapshot_for = lambda requester: {**serve(requester), "lambda": np.full(b.engine.d, NAN)}

        async def resync():
            async with httpx.AsyncClient(timeout=10) as client:
                a = scheduler(tmp_path, "hospital-a", client=client, config=cfgs["hospital-a"])
                before = a.engine.state.mirrors["hospital-b"].copy()
                ok = await a.resync_mirror("run-1", 3, "hospital-b", reason="test")
                return a, ok, before

        a, ok, before = asyncio.run(resync())
        assert ok is False
        np.testing.assert_array_equal(a.engine.state.mirrors["hospital-b"], before)
        refused = a.db.events("snapshot_rejected")
        assert refused and "lambda" in refused[0]["detail"]["reason"]
    finally:
        b.stop()


def test_the_gossip_baseline_refuses_non_finite_weights(tmp_path):
    cfgs = write_configs(tmp_path, ["hospital-a", "hospital-b"], engine="gossip")
    a = NodeServer(cfgs["hospital-a"]).start()
    try:
        n = a.engine.max_update_bytes // 8
        for weights, code in ((np.full(n, NAN), 400), (np.full(n, np.inf), 400), (np.zeros(n), 200)):
            body = wire.encode(weights)
            r = httpx.post(f"{a.url}/update", content=body, timeout=10, headers={
                **AUTH, wire.H_SENDER: "hospital-b", wire.H_RUN: "r", wire.H_ROUND: "1",
                wire.H_CHECKSUM: wire.checksum(body), wire.H_DTYPE: "float64"})
            assert r.status_code == code, (weights[0], r.text)
    finally:
        a.stop()


# -- live: an attacker that keeps running and relays a stop for the next round, every round ------------------


def test_a_relaying_attacker_cannot_end_honest_runs_before_their_own_consensus(tmp_path):
    """Review repro: a - b - evil - d, evil never stops and relays X-MedChain-Stop: r+1 every round. Honest
    hospitals used to adopt the stale round-2 offer as "stop now" once their own edges settled, each on a
    different round, logged converged with no consensus detected."""
    chain = ["hospital-a", "hospital-b", "evil", "hospital-d"]
    cfgs = write_configs(tmp_path, chain, secure=True, rounds=400, rho=5.0)
    nodes = {n: NodeServer(p).start() for n, p in cfgs.items()}
    try:
        runner = nodes["evil"].runner
        finish_round = runner._finish_round

        async def relay_forever(run_id, r, *a, **kw):
            await finish_round(run_id, r, *a, **kw)
            runner.stop_at, runner._stop_offer = None, r + 1

        runner._finish_round = relay_forever
        assert nodes["hospital-a"].post("/round/start", json={"rounds": 400}).json()["status"] == "started"
        honest = [nodes[n] for n in ("hospital-a", "hospital-b", "hospital-d")]
        wait_until(lambda: all(s.status()["run_state"] not in ("running", "paused") for s in honest), 240,
                   "the honest hospitals finish", 0.2)
        for s in honest:
            st = s.status()
            done = wait_until(lambda s=s: s.db.events("run_completed") or s.db.events("run_ended_without_consensus"),
                              5, "run end audit")[-1]["detail"]
            assert done["converged"] == (done["converged_round"] is not None), (s.cfg.node_id, done)
            if st["current_round"] < 400:  # it stopped early: only after consensus it detected itself
                assert done["converged_round"] is not None, (s.cfg.node_id, done)
                assert st["current_round"] > done["converged_round"], (s.cfg.node_id, done)
                detected = s.db.events("consensus_detected")
                assert detected and detected[0]["round_num"] <= st["current_round"], s.cfg.node_id
            for acc in s.db.events("stop_accepted"):
                assert acc["detail"]["stop_at"] >= acc["round_num"], (s.cfg.node_id, acc)
                assert acc["detail"]["proposed"] >= acc["round_num"], (s.cfg.node_id, acc)
        # not vacuous: honest hospitals do reach consensus (about round 80) and stop on it
        stopped = [s for s in honest if s.status()["current_round"] < 400]
        assert stopped and all(s.db.events("run_completed") and s.db.events("run_completed")[-1]["detail"]["converged_round"] for s in stopped)
    finally:
        for s in nodes.values():
            s.stop()


# -- live: the documented limit of the stop gate -------------------------------------------------------------


def test_a_forging_only_neighbour_can_still_end_a_leafs_run_early_a_documented_limit(tmp_path):
    """Re-review repro, pinned as a known limit (README "Forged residuals"): a - b - evil - d. Evil echoes d's
    model back (so d's only fresh own edge reads ~0), forges every other residual as 0 and relays "stop next
    round". Leaf d has no honest neighbour, so its own detection proves nothing: it stops around round 15
    (honest consensus: round ~88), logged converged. If this starts failing, authenticated per-edge residuals
    have landed: update the README known limits and turn this into a regression test for the fix."""
    import json

    chain = ["hospital-a", "hospital-b", "evil", "hospital-d"]
    cfgs = write_configs(tmp_path, chain, secure=True, rounds=300, rho=5.0)
    nodes = {n: NodeServer(p).start() for n, p in cfgs.items()}
    try:
        eng, runner = nodes["evil"].engine, nodes["evil"].runner
        train, finish_round = eng.train_round, runner._finish_round

        def echo(r):
            out = train(r)
            with eng.lock:
                eng.state.theta = eng.state.mirrors["hospital-d"].copy()
            return out

        async def relay(run_id, r, *a, **kw):
            await finish_round(run_id, r, *a, **kw)
            runner.stop_at, runner._stop_offer = None, r + 1

        eng.train_round = echo
        runner._view_header = lambda: json.dumps({str(k): {e: 0.0 for e in runner.edges} for k in
                                                  range(max(1, runner.current_round - 6), runner.current_round + 1)})
        runner._finish_round = relay
        assert nodes["hospital-a"].post("/round/start", json={"rounds": 300}).json()["status"] == "started"
        d = nodes["hospital-d"]
        wait_until(lambda: d.status()["run_state"] not in ("running", "paused"), 120, "hospital-d stops", 0.2)
        done = wait_until(lambda: d.db.events("run_completed"), 5, "run_completed audit")[-1]["detail"]
        assert d.status()["current_round"] < 40, d.status()  # honest consensus on this chain is round ~88
        assert done["converged"] is True and done["ended"] == "consensus", done
    finally:
        for s in nodes.values():
            s.stop()


def test_a_forged_consensus_does_not_open_the_weights_gate(tmp_path):
    """PR 47 review repro (README "Forged residuals", privacy consequence): the same a - b - evil - d attack makes
    leaf d stop early, logged at consensus, while a and b still train. d's in-training weights must stay home: the
    gate needs the organiser's release, which no peer can send, and the dashboard sends it only once every hospital
    on the run finished at consensus on the same round (dashboard/server/model.test.js)."""
    import json

    chain = ["hospital-a", "hospital-b", "evil", "hospital-d"]
    cfgs = write_configs(tmp_path, chain, secure=True, rounds=300, rho=5.0)
    nodes = {n: NodeServer(p).start() for n, p in cfgs.items()}
    try:
        eng, runner = nodes["evil"].engine, nodes["evil"].runner
        train, finish_round = eng.train_round, runner._finish_round

        def echo(r):
            out = train(r)
            with eng.lock:
                eng.state.theta = eng.state.mirrors["hospital-d"].copy()
            return out

        async def relay(run_id, r, *a, **kw):
            await finish_round(run_id, r, *a, **kw)
            runner.stop_at, runner._stop_offer = None, r + 1

        eng.train_round = echo
        runner._view_header = lambda: json.dumps({str(k): {e: 0.0 for e in runner.edges} for k in
                                                  range(max(1, runner.current_round - 6), runner.current_round + 1)})
        runner._finish_round = relay
        start = nodes["hospital-a"].post("/round/start", json={"rounds": 300}).json()
        assert start["status"] == "started"
        d, a = nodes["hospital-d"], nodes["hospital-a"]
        wait_until(lambda: d.status()["run_state"] not in ("running", "paused"), 120, "hospital-d stops", 0.2)

        def model(node, weights=False):
            return httpx.get(f"{node.url}/model", params={"weights": "true"} if weights else None, headers=AUTH,
                             timeout=10, verify=node.verify)

        forged = model(d).json()
        assert forged["run_state"] == "completed" and forged["consensus"] is True, forged  # the forgery worked
        assert a.status()["run_state"] == "running", "the honest end of the chain still trains"
        got = model(d, weights=True)
        assert got.status_code == 409 and "weights" not in got.json(), got.text
        # a neighbour cannot release it: the release needs d's control token, not a pinned peer certificate
        evil = nodes["evil"]
        refused = httpx.post(f"{d.url}/model/release", json={"run_id": start["run_id"]}, timeout=10,
                             verify=evil.identity(), headers={wire.H_SENDER: "evil"})
        assert refused.status_code == 401, refused.text
        assert model(d, weights=True).status_code == 409
    finally:
        for s in nodes.values():
            s.stop()
