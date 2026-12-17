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
        sites = bm.dirichlet_sites(X, y, n_rows=2000, n_sites=5, alpha=alpha, rng=np.random.default_rng(2))
        assert sum(len(s[2]) for s in sites) == 2000 and min(len(s[2]) for s in sites) >= 30
        return np.std([s[2].mean() for s in sites])

    assert spread(0.1) > 3 * spread(100.0)


def test_ci_and_worst_site_gain():
    c = bm.ci([0.1, 0.2, 0.3, math.nan])
    assert c["n"] == 3 and c["mean"] == pytest.approx(0.2) and c["lo"] < 0.2 < c["hi"]
    assert bm.ci([math.nan])["mean"] is None
    row = lambda loc, sh: {"chain": {"rounds": 1, "bytes": 1, "seconds": 0, "max_residual": 0},  # noqa: E731
                           "sites": {f"s{i}": {"n_train": 10, "positive_rate": 0.5,
                                               "local": {"accuracy": lo, "auc": lo},
                                               "shared": {"accuracy": s, "auc": s},
                                               "shared_cal": {"accuracy": s, "auc": s}}
                                     for i, (lo, s) in enumerate(zip(loc, sh))}}
    out = bm.summarize([row([0.8, 0.6], [0.9, 0.5]), row([0.8, 0.6], [0.7, 0.9])])
    assert out["worst_site_gain"]["shared"]["accuracy"]["mean"] == pytest.approx((-0.1 + -0.1) / 2)


def test_quick_end_to_end_run(tmp_path):
    bm.main(["--out", str(tmp_path), "--splits", "1", "--alphas", "1", "--cardio-rows", "600", "--rounds", "20"])
    r = json.loads((tmp_path / "benchmark.json").read_text())
    assert set(r["natural"]["sites"]) == set(bm.UCI_SITES)
    for s in r["natural"]["sites"].values():
        assert set(bm.METHODS) <= set(s) and 0 <= s["shared"]["accuracy"]["mean"] <= 1
    assert set(r["dirichlet"]) == {"1"} and "shared_cal" in r["dirichlet"]["1"]["worst_site_gain"]
    assert (tmp_path / "benchmark.png").stat().st_size > 10_000
