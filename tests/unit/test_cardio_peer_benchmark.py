"""Tests for experiments/cardio_peer_benchmark.py (Framingham peer dataset benchmark)."""

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "experiments"))
import cardio_peer_benchmark as cpb  # noqa: E402


def test_load_framingham_has_expected_shape_and_binary_target():
    X, y, features = cpb.load_framingham()
    assert X.shape == (4240, 15)
    assert y.shape == (4240,)
    assert set(np.unique(y)) == {0, 1}
    assert "age" in features and "sysBP" in features and "totChol" in features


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


def test_quick_end_to_end_benchmark(tmp_path):
    rc = cpb.main(["--out", str(tmp_path), "--quick", "--no-cardio-train"])
    assert rc == 0
    summary = json.loads((tmp_path / "cardio_peer_benchmark.json").read_text(encoding="utf-8"))
    assert len(summary["models"]) == 9
    assert summary["best_model"]["cv_roc_auc"] > 0.5
    assert (tmp_path / "cardio_peer_metrics.csv").exists()
    for plot_name in ("cardio_roc_curves.png", "cardio_confusion_matrices.png", "cardio_feature_importance.png"):
        assert (tmp_path / plot_name).stat().st_size > 5_000
