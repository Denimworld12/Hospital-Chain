"""ModelSpec: the linear default is the original model bit for bit; the MLP trains over the same chain."""

from pathlib import Path

import numpy as np
import pytest
import torch

from node.config import build_config
from node.qgadmm import quantizer as qz
from node.qgadmm.engine import LINEAR, LOGISTIC, QGADMMEngine
from node.qgadmm.model_spec import MLP_HIDDEN, ModelSpec, get_spec
from node.qgadmm.scheduler import simulate
from node.qgadmm.state import ChainPosition
from node.trainer import LocalTrainer

ROOT = Path(__file__).resolve().parents[2]
SLICES = ROOT / "data" / "slices"
UCI = ("hospital-a", "hospital-b", "hospital-c")


def uci_chain(model, bits=qz.FULL_PRECISION_BITS, rho=24.0):
    engines = []
    for i, node in enumerate(UCI):
        t = LocalTrainer(SLICES / f"{node}.csv", test_fraction=0.25, seed=7, learning_rate=0.005, local_epochs=2)
        engines.append(QGADMMEngine(t.X_train, t.y_train, t.X_test, t.y_test, position=ChainPosition(UCI, node),
                                    rho=rho, alpha=1.0, bits=bits, local_epochs=50, lr=0.01, seed=42 + i + 1,
                                    model=model))
    return engines


def test_the_default_spec_is_the_original_linear_model():
    e = uci_chain(None)[0]
    assert e.spec == get_spec() == ModelSpec() and e.spec.architecture == "linear"
    assert isinstance(e.model, torch.nn.Linear) and e.d == e.n_features + 1
    assert not e.state.theta.any() and not e.state.theta_hat.any()  # starts at zero, as before
    theta = np.arange(e.d, dtype=np.float64) / 10
    e._load_theta(theta)
    # theta is still [weights..., bias], in the order the hand-written loader used
    np.testing.assert_array_equal(e.model.weight.detach().numpy().reshape(-1), theta[:-1])
    np.testing.assert_array_equal(e.model.bias.detach().numpy(), theta[-1:])
    np.testing.assert_array_equal(e._theta_tensor().detach().numpy(), theta)
    assert get_spec("linear", LINEAR).task == LINEAR


def test_spec_hash_covers_everything_that_decides_what_theta_means():
    base = get_spec().hash(15)
    assert base == get_spec().hash(15) and len(base) == 32
    others = {get_spec().hash(16), get_spec("linear", LINEAR).hash(15), get_spec("mlp").hash(15),
              ModelSpec("mlp", hidden=(16,)).hash(15), ModelSpec("mlp", hidden=MLP_HIDDEN, init_seed=1).hash(15),
              ModelSpec(features=tuple("abcdefghijklmno")).hash(15)}
    assert base not in others and len(others) == 6


def test_specs_are_validated():
    with pytest.raises(ValueError, match="unknown model"):
        get_spec("cnn")
    with pytest.raises(ValueError, match="hidden"):
        ModelSpec("mlp")
    with pytest.raises(ValueError, match="no hidden"):
        ModelSpec("linear", hidden=(4,))
    with pytest.raises(ValueError, match="unknown task"):
        ModelSpec(task="poisson")
    with pytest.raises(ValueError, match="feature schema"):
        ModelSpec(features=("age",)).build(15)


def test_mlp_starts_every_hospital_at_the_same_point():
    engines = uci_chain("mlp")
    e = engines[1]
    assert e.d == 15 * 32 + 32 + 32 + 1 == get_spec("mlp").n_params(15)
    assert len(list(e.model.parameters())) == 4
    theta0 = get_spec("mlp").initial_theta(15)
    assert np.abs(theta0).max() > 0  # not zero: a zero MLP never breaks the symmetry of its hidden units
    for x in engines:
        np.testing.assert_array_equal(x.state.theta, theta0)
        np.testing.assert_array_equal(x.state.theta_hat, theta0)
        for mirror in x.state.mirrors.values():
            np.testing.assert_array_equal(mirror, theta0)


def test_mlp_primal_gradient_matches_finite_differences():
    e = uci_chain("mlp")[1]
    rng = np.random.default_rng(3)
    for m in e.pos.neighbours:
        e.state.lambdas[m] = rng.normal(0, 1, e.d)
        e.state.mirrors[m] = rng.normal(0, 0.3, e.d)
    theta = e.state.theta + rng.normal(0, 0.05, e.d)
    e._load_theta(theta)
    e.model.zero_grad()
    t = e._theta_tensor()
    (e._local_loss_sum(e._X, e._y) + sum(e._coupling_terms(t).values())).backward()
    grad = torch.nn.utils.parameters_to_vector([p.grad for p in e.model.parameters()]).numpy()

    def f(v):
        return sum(e.lagrangian_terms(v).values())

    for i in rng.choice(e.d, 12, replace=False):
        h = np.zeros(e.d)
        h[i] = 1e-6
        assert grad[i] == pytest.approx((f(theta + h) - f(theta - h)) / 2e-6, rel=1e-4, abs=1e-6)


@pytest.mark.parametrize("bits", [8, qz.FULL_PRECISION_BITS])
def test_mlp_chain_trains_toward_consensus_with_bit_exact_mirrors(bits):
    """The MLP is not convex, so this asks for a shrinking residual rather than the linear model's 1e-3 consensus.
    (At b=2 one scale for all 545 coordinates is too coarse for it: per-block scales are the next change.)"""
    engines = uci_chain("mlp", bits=bits, rho=50.0)

    def check(rec):
        for a, b in zip(engines, engines[1:]):
            assert a.state.theta_hat.tobytes() == b.state.mirrors[a.pos.node_id].tobytes(), rec.round
            assert b.state.theta_hat.tobytes() == a.state.mirrors[b.pos.node_id].tobytes(), rec.round

    res = simulate(engines, 200, epsilon=1e-3, on_round=check)
    peak = max(r.max_residual for r in res.rounds)
    assert res.final.max_residual < 0.1 * peak, (peak, res.final.max_residual)
    assert res.final.payload_bytes == 4 * qz.payload_bytes(bits, engines[0].d)  # 4 packets on a 3-chain
    for e in engines:
        ev = e.evaluate()
        assert ev.n_test == len(e.y_test) and 0.6 < ev.accuracy <= 1.0, (e.pos.node_id, ev)
        p = 1 / (1 + np.exp(-e.scores(e.X_test)))
        assert ((p >= 0.5).astype(int) == e.y_test).mean() == ev.accuracy


def test_a_checkpoint_from_another_model_is_refused(tmp_path):
    lin = uci_chain(None)[0]
    path = tmp_path / "a.ckpt"
    lin.save(path)
    other = uci_chain(ModelSpec("linear", LOGISTIC, features=tuple(f"f{i}" for i in range(15))))[0]
    with pytest.raises(ValueError, match="model spec"):
        other.restore(path)
    assert uci_chain(None)[0].restore(path)


def test_config_model_key(tmp_path):
    raw = {"node_id": "a", "data_slice": "x.csv", "shared_secret": "s", "engine": "qgadmm", "chain": ["a", "b"],
           "neighbours": [{"id": "b", "url": "http://b:8000"}]}
    assert build_config(raw).model == "linear"
    assert build_config(raw | {"model": "mlp"}).model == "mlp"
    with pytest.raises(ValueError, match="unknown model"):
        build_config(raw | {"model": "cnn"})
    with pytest.raises(ValueError, match="needs an ADMM engine"):
        build_config({**raw, "engine": "gossip", "model": "mlp"})


def test_per_block_ranges_cut_the_mlp_residual_at_two_bits():
    """b=2 with one range for all 545 coordinates leaves the MLP chain far apart; one range per 16 coordinates
    brings it ~20x closer, at 289 bytes a packet instead of 145 (b=4 with one range does better still)."""
    def final(block):
        engines = uci_chain("mlp", bits=2, rho=50.0)
        for e in engines:
            e.block_size = block
        res = simulate(engines, 200, epsilon=1e-3)
        assert res.final.payload_bytes == 4 * qz.payload_bytes(2, engines[0].d, block_size=block)
        return res.final.max_residual

    assert final(16) < final(None) / 10


def test_config_block_size_key():
    raw = {"node_id": "a", "data_slice": "x.csv", "shared_secret": "s", "engine": "qgadmm", "chain": ["a", "b"],
           "neighbours": [{"id": "b", "url": "http://b:8000"}]}
    assert build_config(raw).block_size == 0
    assert build_config(raw | {"block_size": 64}).block_size == 64
    with pytest.raises(ValueError, match="block_size"):
        build_config(raw | {"block_size": -1})
