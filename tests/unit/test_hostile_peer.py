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


def test_a_neighbour_cannot_drag_the_mirror_by_more_than_the_per_round_cap():
    """The scout held its claimed model at +1e6; one such packet must not move the victim's mirror at all."""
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
            assert s.status()["run_state"] == "completed" and s.status()["current_round"] == 8, n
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
            assert st["run_state"] == "completed" and st["current_round"] == rounds, (s.cfg.node_id, st)
            done = wait_until(lambda s=s: s.db.events("run_completed"), 5, "run_completed audit")[-1]["detail"]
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
