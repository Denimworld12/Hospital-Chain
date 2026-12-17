"""Tests for experiments/cardio_peer_benchmark.py and data/prepare_framingham.py.

The Framingham CSV is not committed (data/prepare_framingham.py fetches it), so
the real-data test skips when it is absent and the end-to-end smoke run uses a
small synthetic file with the same columns.
"""

import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "experiments"))
sys.path.insert(0, str(ROOT / "data"))
import cardio_peer_benchmark as cpb  # noqa: E402
import prepare_framingham  # noqa: E402

COLUMNS = prepare_framingham.HEADER.split(",")


@pytest.fixture
def synthetic_framingham(tmp_path) -> Path:
    """A 400-row synthetic CSV with the Framingham columns, a learnable target and some `NA` / blank cells."""
    rng = np.random.default_rng(0)
    n = 400
    age = rng.integers(32, 70, n)
    male = rng.integers(0, 2, n)
    sys_bp = rng.normal(130, 20, n).round()
    tot_chol = rng.normal(235, 40, n).round()
    smoker = rng.integers(0, 2, n)
    logit = -9.5 + 0.09 * age + 0.5 * male + 0.02 * sys_bp + 0.004 * tot_chol + 0.3 * smoker
    chd = (rng.random(n) < 1 / (1 + np.exp(-logit))).astype(int)
    values = {
        "male": male, "age": age, "education": rng.integers(1, 5, n), "currentSmoker": smoker,
        "cigsPerDay": smoker * rng.integers(1, 30, n), "BPMeds": rng.integers(0, 2, n),
        "prevalentStroke": np.zeros(n, int), "prevalentHyp": (sys_bp > 140).astype(int),
        "diabetes": rng.integers(0, 2, n), "totChol": tot_chol, "sysBP": sys_bp,
        "diaBP": (sys_bp * 0.6).round(), "BMI": rng.normal(26, 4, n).round(2),
        "heartRate": rng.normal(75, 12, n).round(), "glucose": rng.normal(82, 20, n).round(),
        "TenYearCHD": chd,
    }
    lines = [",".join(COLUMNS)]
    for i in range(n):
        cells = [str(values[c][i]) for c in COLUMNS]
        if i % 17 == 0:
            cells[COLUMNS.index("glucose")] = "NA"
        if i % 23 == 0:
            cells[COLUMNS.index("education")] = ""
        lines.append(",".join(cells))
    path = tmp_path / "framingham_synthetic.csv"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


@pytest.mark.skipif(not cpb.DEFAULT_FRAMINGHAM.is_file(),
                    reason="Framingham CSV not fetched; run python3 data/prepare_framingham.py")
def test_load_framingham_has_expected_shape_and_binary_target():
    X, y, features = cpb.load_framingham()
    assert X.shape == (4240, 15)
    assert y.shape == (4240,)
    assert set(np.unique(y)) == {0, 1}
    assert "age" in features and "sysBP" in features and "totChol" in features


def test_load_framingham_reads_na_and_blank_as_missing(synthetic_framingham):
    X, y, features = cpb.load_framingham(synthetic_framingham)
    assert X.shape == (400, 15)
    assert np.isnan(X[0, features.index("glucose")])
    assert np.isnan(X[0, features.index("education")])


def test_evaluate_predictions_returns_all_required_metrics():
    y_true = np.array([0, 0, 1, 1, 0, 1])
    y_proba = np.array([0.1, 0.2, 0.8, 0.9, 0.6, 0.4])
    m = cpb.evaluate_predictions(y_true, y_proba, threshold=0.50)
    expected_keys = {
        "roc_auc", "pr_auc", "accuracy", "balanced_accuracy", "precision",
        "recall", "specificity", "f1_score", "log_loss", "brier_score",
        "tp", "fp", "tn", "fn",
    }
    assert expected_keys <= set(m)
    assert m["tp"] == 2 and m["fp"] == 1 and m["tn"] == 2 and m["fn"] == 1
    assert 0.0 <= m["roc_auc"] <= 1.0


def test_bootstrap_auc_ci_brackets_the_point_estimate():
    rng = np.random.default_rng(1)
    y = rng.integers(0, 2, 300)
    proba = np.clip(y * 0.3 + rng.random(300) * 0.7, 0, 1)
    low, high = cpb.bootstrap_auc_ci(y, proba, n_resamples=300, seed=0)
    auc = cpb.roc_auc_score(y, proba)
    assert low < auc < high
    assert (low, high) == cpb.bootstrap_auc_ci(y, proba, n_resamples=300, seed=0)


def test_quick_end_to_end_benchmark(tmp_path, synthetic_framingham):
    out = tmp_path / "out"
    rc = cpb.main(["--framingham", str(synthetic_framingham), "--out", str(out), "--quick", "--no-cardio-train"])
    assert rc == 0
    summary = json.loads((out / "cardio_peer_benchmark.json").read_text(encoding="utf-8"))
    assert len(summary["models"]) == 9
    assert "\\" not in summary["dataset"]["path"]
    for row in summary["models"]:
        assert row["roc_auc_ci_low"] <= row["roc_auc"] <= row["roc_auc_ci_high"]
    best = summary["best_model"]
    assert best["cv_roc_auc"] > 0.5
    assert set(best) >= {"youden_threshold", "youden_threshold_metrics"}
    assert b"\r" not in (out / "cardio_peer_metrics.csv").read_bytes()
    assert b"\r" not in (out / "cardio_peer_benchmark.json").read_bytes()
    for plot_name in ("cardio_roc_curves.png", "cardio_confusion_matrices.png", "cardio_feature_importance.png"):
        assert (out / plot_name).stat().st_size > 5_000


def test_missing_framingham_file_points_at_the_fetch_script(tmp_path, capsys):
    rc = cpb.main(["--framingham", str(tmp_path / "absent.csv"), "--out", str(tmp_path / "out")])
    assert rc == 2
    assert "prepare_framingham.py" in capsys.readouterr().err


def test_prepare_framingham_rejects_bytes_with_the_wrong_checksum():
    with pytest.raises(ValueError, match="SHA-256"):
        prepare_framingham.normalise(b"male,age\r1,39\r")
