"""experiments/benchmark.py: the pieces behind the per-site evidence, and a tiny end-to-end run."""

import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "experiments"))
import benchmark as bm  # noqa: E402


def test_platt_recovers_a_known_calibration_and_never_flips_the_ranking():
    rng = np.random.default_rng(0)
    z = rng.normal(0, 2, 5000)
    y = (rng.random(5000) < 1 / (1 + np.exp(-(0.5 * z - 1.0)))).astype(int)
    a, b = bm.platt(z, y)
    assert a == pytest.approx(0.5, abs=0.05) and b == pytest.approx(-1.0, abs=0.1)
    a, _ = bm.platt(z, 1 - y)  # an anti-correlated score: shift only, a stays 1
    assert a == 1.0
    a, b = bm.platt(z[:20], np.ones(20, dtype=int))  # one class seen: base-rate shift only
    assert a == 1.0 and math.isfinite(b)


def test_dirichlet_sites_skew_labels_more_at_small_alpha():
    rng = np.random.default_rng(1)
    X = rng.normal(size=(4000, 3))
    y = (rng.random(4000) < 0.5).astype(int)

    def spread(alpha):
        sites, draws = bm.dirichlet_sites(X, y, n_rows=2000, n_sites=5, alpha=alpha, rng=np.random.default_rng(2))
        assert draws >= 1
        assert sum(len(s[2]) for s in sites) == 2000 and min(len(s[2]) for s in sites) >= 30
        return np.std([s[2].mean() for s in sites])

    assert spread(0.1) > 3 * spread(100.0)


def test_metrics_do_not_reward_predicting_one_class():
    y = np.array([1] * 18 + [0, 0])
    everyone = bm.score(np.full(20, 3.0), y)  # "positive" for every patient at a 90% positive site
    assert everyone["accuracy"] == pytest.approx(0.9)
    assert everyone["balanced_accuracy"] == 0.5 and everyone["specificity"] == 0.0 and everyone["auc"] == 0.5
    assert bm.score(np.full(20, 3.0), np.ones(20, dtype=int))["auc"] != bm.score(np.full(20, 3.0), y)["auc"]
    assert math.isnan(bm.score(np.zeros(5), np.ones(5, dtype=int))["balanced_accuracy"])  # one-class test set
    z = np.linspace(40, 60, 20)  # far out in the tail: a monotone rescaling must not change the ranking
    assert bm.score(z, y)["auc"] == bm.score(3 * z + 1, y)["auc"]
    good = bm.score(np.where(y == 1, 2.0, -2.0), y)
    assert good["balanced_accuracy"] == 1.0 and good["brier"] < everyone["brier"]


def test_intervals_are_corrected_clipped_and_absent_for_tiny_n():
    v = [0.9, 0.95, 1.0, 1.0, 0.98]
    c = bm.ci(v, bounds=(0, 1))
    plain = 2.776 * np.std(v, ddof=1) / math.sqrt(5)  # the uncorrected t half-width
    assert c["hi"] == 1.0 and (c["mean"] - c["lo"]) > plain, "corrected for overlapping splits, clipped to 1"
    assert bm.ci([0.1, 0.2])["lo"] is None and bm.ci([0.1, 0.2])["n"] == 2
    assert "no interval" in bm.fmt(bm.ci([0.1, 0.2]))
    assert bm.ci([math.nan])["mean"] is None


def site(**m):
    return {"n_train": 10, "n_test": 5, "positive_rate": 0.5, "test_one_class": False,
            **{k: {"balanced_accuracy": v, "auc": v, "brier": 1 - v, "accuracy": v, "sensitivity": v,
                   "specificity": v, "log_loss": 1 - v} for k, v in m.items()}}


def chain(converged):
    return {"rounds": 300, "round_limit": 300, "converged": converged, "converged_at": 120 if converged else None,
            "max_residual": 1e-4 if converged else 0.5, "site_spread": 0.1, "draws": 1, "bytes": 1, "seconds": 0}


def test_summary_reports_convergence_paired_gains_and_the_worst_site():
    def row(loc, sh, converged):
        return {"chain": chain(converged), "sites": {f"s{i}": site(base_rate=0.5, local=lo, shared=s, shared_cal=s,
                                                                    pooled=s)
                                                      for i, (lo, s) in enumerate(zip(loc, sh))}}
    out = bm.summarize([row([0.8, 0.6], [0.9, 0.5], True), row([0.8, 0.6], [0.7, 0.9], False),
                        row([0.8, 0.6], [0.9, 0.7], False)])
    assert out["chain"]["converged"] == 1 and out["chain"]["of"] == 3
    assert out["chain"]["converged_at"] == [120, None, None] and out["chain"]["max_residual"][1] == 0.5
    w = out["worst_site_gain"]["shared"]["balanced_accuracy"]
    assert w["mean"] == pytest.approx((-0.1 - 0.1 + 0.1) / 3) and w["worst_site"] == {"s1": 1, "s0": 2}
    assert w["no_effect"]["mean"] < 0, "the minimum of noisy gains is negative with no effect at all"
    g = out["gain"]["s1"]["shared"]["balanced_accuracy"]
    assert g["mean"] == pytest.approx((-0.1 + 0.3 + 0.1) / 3) and g["n"] == 3
    # Brier: lower is better, so a lower Brier is a positive gain
    assert out["gain"]["s1"]["shared"]["brier"]["mean"] == pytest.approx(g["mean"])


def test_a_chain_that_hits_the_round_limit_is_reported_as_not_converged():
    sites = bm.uci_sites()[:2]
    train = [(n, X, y) for n, X, y in sites]
    theta, info = bm.run_chain(train, bits=2, rho=5.0, local_epochs=5, lr=0.01, rounds=3, epsilon=1e-3, seed=0)
    assert info["converged"] is False and info["converged_at"] is None and info["rounds"] == 3
    assert info["max_residual"] > 1e-3 and theta.shape == (sites[0][1].shape[1] + 1,)


def test_quick_end_to_end_run(tmp_path):
    bm.main(["--out", str(tmp_path), "--splits", "1", "--alphas", "1", "--cardio-rows", "600", "--rounds", "20"])
    r = json.loads((tmp_path / "benchmark.json").read_text())
    assert set(r["natural"]["sites"]) == set(bm.UCI_SITES)
    for s in r["natural"]["sites"].values():
        assert set(bm.METHODS) <= set(s) and 0 <= s["shared"]["balanced_accuracy"]["mean"] <= 1
        assert s["base_rate"]["balanced_accuracy"]["mean"] == 0.5
    assert r["natural"]["chain"]["of"] == 1 and r["natural"]["chain"]["converged"] == 0  # 20 rounds: never
    assert set(r["dirichlet"]) == {"1"} and "shared_cal" in r["dirichlet"]["1"]["worst_site_gain"]
    assert (tmp_path / "benchmark.png").stat().st_size > 10_000
