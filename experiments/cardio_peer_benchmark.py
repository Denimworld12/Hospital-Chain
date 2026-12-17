"""Framingham teaching-extract benchmark, with a separate cardio_train reference table.

    python3 data/prepare_framingham.py                          # fetch the dataset (not committed)
    python experiments/cardio_peer_benchmark.py                 # full benchmark + plots in experiments/out/
    python experiments/cardio_peer_benchmark.py --quick         # fast smoke run (smaller grids and models)

Evaluates 9 classifiers on the Framingham teaching extract
(`data/cardio/framingham_cardiovascular.csv`, target `TenYearCHD`: 10-year
incident coronary heart disease) and, separately, 4 classifiers on
`data/cardio/cardio_train.csv` (target `cardio`: present cardiovascular
disease). The two are independent benchmarks on different targets and feature
sets; no model trained on one dataset is evaluated on the other.

All preprocessing (median imputation and feature scaling), hyperparameter search
and threshold selection (Youden's J on out-of-fold training predictions) are fit
strictly on the training split so the held-out test set remains leak-free. Test
ROC-AUC is reported with a bootstrap 95% confidence interval. Several models use
balanced class weights, so their scores rank patients but are not risk
probabilities.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from sklearn.calibration import CalibratedClassifierCV  # noqa: E402
from sklearn.ensemble import ExtraTreesClassifier, GradientBoostingClassifier, RandomForestClassifier  # noqa: E402
from sklearn.impute import SimpleImputer  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import (  # noqa: E402
    accuracy_score,
    average_precision_score,
    balanced_accuracy_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    log_loss,
    precision_score,
    recall_score,
    roc_auc_score,
    roc_curve,
)
from sklearn.model_selection import GridSearchCV, StratifiedKFold, cross_val_predict, train_test_split  # noqa: E402
from sklearn.naive_bayes import GaussianNB  # noqa: E402
from sklearn.neighbors import KNeighborsClassifier  # noqa: E402
from sklearn.neural_network import MLPClassifier  # noqa: E402
from sklearn.pipeline import Pipeline  # noqa: E402
from sklearn.preprocessing import StandardScaler  # noqa: E402
from sklearn.svm import SVC  # noqa: E402
from xgboost import XGBClassifier  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from node.assess.features import RAW, bmi as compute_bmi, clean_mask  # noqa: E402
from node.assess.train_tabular import load_csv as load_cardio_csv  # noqa: E402

DEFAULT_FRAMINGHAM = ROOT / "data/cardio/framingham_cardiovascular.csv"
DEFAULT_CARDIO = ROOT / "data/cardio/cardio_train.csv"
DEFAULT_OUT = ROOT / "experiments/out"

BOOTSTRAP_RESAMPLES = 2000

INDIGO, GOLD, ORANGE, SKY, SAGE = "#234386", "#ffc400", "#ed7328", "#6aa8dc", "#a2d3a6"


def load_framingham(path: str | Path = DEFAULT_FRAMINGHAM) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """Load Framingham CSV (`NA` / empty strings coerced to NaN) and split features from `TenYearCHD`."""
    with Path(path).open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        fieldnames = list(reader.fieldnames or [])
        feature_names = [c for c in fieldnames if c != "TenYearCHD"]
        rows, labels = [], []
        for row in reader:
            rows.append([float(row[c]) if row[c] not in ("", "NA", "NaN") else np.nan for c in feature_names])
            labels.append(int(float(row["TenYearCHD"])))
    return np.asarray(rows, dtype=float), np.asarray(labels, dtype=int), feature_names


def evaluate_predictions(y_true: np.ndarray, y_proba: np.ndarray, threshold: float = 0.50) -> dict:
    """Compute classification, discrimination, calibration, and confusion-matrix metrics."""
    y_pred = (y_proba >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred).ravel()
    spec = tn / (tn + fp) if (tn + fp) > 0 else 0.0
    return {
        "roc_auc": round(float(roc_auc_score(y_true, y_proba)), 4),
        "pr_auc": round(float(average_precision_score(y_true, y_proba)), 4),
        "accuracy": round(float(accuracy_score(y_true, y_pred)), 4),
        "balanced_accuracy": round(float(balanced_accuracy_score(y_true, y_pred)), 4),
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        "specificity": round(float(spec), 4),
        "f1_score": round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
        "log_loss": round(float(log_loss(y_true, y_proba)), 4),
        "brier_score": round(float(brier_score_loss(y_true, y_proba)), 4),
        "tp": int(tp),
        "fp": int(fp),
        "tn": int(tn),
        "fn": int(fn),
    }


def bootstrap_auc_ci(
    y_true: np.ndarray, y_proba: np.ndarray, n_resamples: int = BOOTSTRAP_RESAMPLES, seed: int = 0,
) -> tuple[float, float]:
    """95% percentile bootstrap interval for test ROC-AUC.

    The same seed draws the same resamples for every model, so intervals of
    different models on one test set are comparable.
    """
    rng = np.random.default_rng(seed)
    n = len(y_true)
    aucs = []
    for _ in range(n_resamples):
        idx = rng.integers(0, n, n)
        if y_true[idx].min() == y_true[idx].max():
            continue
        aucs.append(roc_auc_score(y_true[idx], y_proba[idx]))
    low, high = np.percentile(aucs, [2.5, 97.5])
    return round(float(low), 4), round(float(high), 4)


def _with_ci(metrics: dict, y_true: np.ndarray, y_proba: np.ndarray, n_resamples: int, seed: int) -> dict:
    low, high = bootstrap_auc_ci(y_true, y_proba, n_resamples=n_resamples, seed=seed)
    out = {}
    for key, value in metrics.items():
        out[key] = value
        if key == "roc_auc":
            out["roc_auc_ci_low"], out["roc_auc_ci_high"] = low, high
    return out


def _build_pipeline(estimator, scale: bool) -> Pipeline:
    steps: list[tuple[str, object]] = [("imputer", SimpleImputer(strategy="median"))]
    if scale:
        steps.append(("scaler", StandardScaler()))
    steps.append(("clf", estimator))
    return Pipeline(steps)


def build_candidate_models(neg_pos_ratio: float, seed: int = 42, quick: bool = False) -> list[tuple[str, Pipeline]]:
    """Return the 9 benchmark models wrapped in leak-free preprocessing pipelines."""
    n_trees = 40 if quick else 250
    n_boost = 40 if quick else 150
    return [
        ("Logistic Regression", _build_pipeline(
            LogisticRegression(class_weight="balanced", max_iter=1000, random_state=seed), scale=True)),
        ("Extra Trees", _build_pipeline(
            ExtraTreesClassifier(n_estimators=n_trees, max_depth=8, class_weight="balanced",
                                 random_state=seed, n_jobs=-1), scale=False)),
        ("Multi-Layer Perceptron", _build_pipeline(
            MLPClassifier(hidden_layer_sizes=(64, 32), max_iter=200 if quick else 500,
                          random_state=seed, early_stopping=True), scale=True)),
        ("Gaussian Naive Bayes", _build_pipeline(GaussianNB(), scale=True)),
        ("Support Vector Machine (RBF)", _build_pipeline(
            CalibratedClassifierCV(SVC(kernel="rbf", C=1.0, class_weight="balanced", random_state=seed), cv=3),
            scale=True)),
        ("Random Forest", _build_pipeline(
            RandomForestClassifier(n_estimators=n_trees, max_depth=8, class_weight="balanced",
                                   random_state=seed, n_jobs=-1), scale=False)),
        ("Gradient Boosting", _build_pipeline(
            GradientBoostingClassifier(n_estimators=n_boost, learning_rate=0.05, max_depth=4,
                                       random_state=seed), scale=False)),
        ("XGBoost", _build_pipeline(
            XGBClassifier(n_estimators=n_boost, learning_rate=0.05, max_depth=4,
                          scale_pos_weight=neg_pos_ratio, random_state=seed, eval_metric="logloss",
                          n_jobs=1, verbosity=0), scale=False)),
        ("K-Nearest Neighbors", _build_pipeline(
            KNeighborsClassifier(n_neighbors=9, weights="distance"), scale=True)),
    ]


def benchmark_cardio_train(csv_path: Path, seed: int = 42, quick: bool = False) -> list[dict]:
    """Evaluate baseline models on the Kaggle cardio_train.csv dataset (a separate benchmark)."""
    cols, y = load_cardio_csv(csv_path)
    keep = clean_mask(cols)
    cols = {k: v[keep] for k, v in cols.items()}
    y = y[keep]
    if quick and len(y) > 4000:
        idx = np.random.default_rng(seed).choice(len(y), 4000, replace=False)
        cols = {k: v[idx] for k, v in cols.items()}
        y = y[idx]

    b = compute_bmi(cols["height"], cols["weight"])
    X = np.column_stack([cols["age"], *[cols[k] for k in RAW], b])
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.20, random_state=seed, stratify=y)

    n_est = 40 if quick else 150
    candidates = [
        ("XGBoost", _build_pipeline(
            XGBClassifier(n_estimators=n_est, learning_rate=0.08, max_depth=4,
                          random_state=seed, eval_metric="logloss", n_jobs=-1, verbosity=0), scale=False)),
        ("Gradient Boosting", _build_pipeline(
            GradientBoostingClassifier(n_estimators=n_est, learning_rate=0.08, max_depth=4,
                                       random_state=seed), scale=False)),
        ("Random Forest", _build_pipeline(
            RandomForestClassifier(n_estimators=n_est, max_depth=10, random_state=seed, n_jobs=-1), scale=False)),
        ("Logistic Regression", _build_pipeline(
            LogisticRegression(max_iter=1000, random_state=seed), scale=True)),
    ]

    rows = []
    for name, pipe in candidates:
        pipe.fit(X_train, y_train)
        proba = pipe.predict_proba(X_test)[:, 1]
        metrics = _with_ci(evaluate_predictions(y_test, proba, threshold=0.50), y_test, proba,
                           n_resamples=200 if quick else BOOTSTRAP_RESAMPLES, seed=seed)
        rows.append({"dataset": "cardio_train.csv", "model": name, **metrics})
    rows.sort(key=lambda r: r["roc_auc"], reverse=True)
    return rows


def _write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _plot_results(
    out_dir: Path,
    y_test: np.ndarray,
    roc_entries: list[tuple[str, np.ndarray]],
    best_name: str,
    best_proba: np.ndarray,
    youden_threshold: float,
    default_metrics: dict,
    youden_metrics: dict,
    feature_names: list[str],
    feature_scores: np.ndarray,
    is_linear: bool,
) -> None:
    palette = [INDIGO, ORANGE, SAGE, SKY, GOLD]

    fig, ax = plt.subplots(figsize=(9, 6))
    for (name, proba), color in zip(roc_entries, palette):
        fpr, tpr, _ = roc_curve(y_test, proba)
        auc_val = roc_auc_score(y_test, proba)
        ax.plot(fpr, tpr, lw=2, color=color, label=f"{name} (AUC = {auc_val:.3f})")
    ax.plot([0, 1], [0, 1], color="#555555", lw=1.2, linestyle="--", label="Random Chance (AUC = 0.500)")
    ax.set_xlim(0.0, 1.0)
    ax.set_ylim(0.0, 1.03)
    ax.set_xlabel("False Positive Rate (1 - Specificity)")
    ax.set_ylabel("True Positive Rate (Sensitivity / Recall)")
    ax.set_title("ROC Curves - Framingham Teaching Extract (TenYearCHD)")
    ax.grid(alpha=0.3)
    ax.legend(loc="lower right", fontsize=9)
    fig.tight_layout()
    fig.savefig(out_dir / "cardio_roc_curves.png", dpi=200)
    plt.close(fig)

    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8))
    panels = [
        (axes[0], default_metrics, f"Default Threshold (0.50)\nAcc: {default_metrics['accuracy']:.3f} | "
                                   f"Rec: {default_metrics['recall']:.3f} | Spec: {default_metrics['specificity']:.3f}"),
        (axes[1], youden_metrics, f"Youden Threshold ({youden_threshold:.3f}, out-of-fold on train)\n"
                                  f"Bal Acc: {youden_metrics['balanced_accuracy']:.3f} | "
                                  f"Rec: {youden_metrics['recall']:.3f} | "
                                  f"Spec: {youden_metrics['specificity']:.3f}"),
    ]
    for ax, m, title in panels:
        cm = np.array([[m["tn"], m["fp"]], [m["fn"], m["tp"]]])
        ax.imshow(cm, cmap="Blues")
        for i in range(2):
            for j in range(2):
                color = "white" if cm[i, j] > cm.max() * 0.5 else "black"
                ax.text(j, i, str(cm[i, j]), ha="center", va="center", color=color, fontsize=14, fontweight="bold")
        ax.set_xticks([0, 1], labels=["No CHD", "CHD"])
        ax.set_yticks([0, 1], labels=["No CHD", "CHD"])
        ax.set_xlabel("Predicted")
        ax.set_ylabel("Actual")
        ax.set_title(title, fontsize=10)
    fig.suptitle(f"Confusion Matrices - Best Model: {best_name}", fontsize=12, fontweight="bold")
    fig.tight_layout()
    fig.savefig(out_dir / "cardio_confusion_matrices.png", dpi=200)
    plt.close(fig)

    order = np.argsort(feature_scores)
    sorted_names = [feature_names[i] for i in order]
    sorted_vals = feature_scores[order]
    fig, ax = plt.subplots(figsize=(9, 5.5))
    colors = [ORANGE if v > 0 else INDIGO for v in sorted_vals] if is_linear else [INDIGO] * len(sorted_vals)
    ax.barh(sorted_names, sorted_vals, color=colors)
    ax.axvline(0, color="#666666", lw=0.8)
    ax.set_xlabel("Standardized Log-Odds Coefficient" if is_linear else "Relative Feature Importance")
    ax.set_title(f"Feature Impact - {best_name}")
    ax.grid(axis="x", alpha=0.3)
    fig.tight_layout()
    fig.savefig(out_dir / "cardio_feature_importance.png", dpi=200)
    plt.close(fig)


def _display_path(path: Path) -> str:
    """Repo-relative POSIX path when inside the repo, so outputs read the same on every OS."""
    resolved = Path(path).resolve()
    return resolved.relative_to(ROOT).as_posix() if resolved.is_relative_to(ROOT) else resolved.as_posix()


def run_benchmark(
    framingham_csv: Path = DEFAULT_FRAMINGHAM,
    cardio_csv: Path = DEFAULT_CARDIO,
    out_dir: Path = DEFAULT_OUT,
    seed: int = 42,
    quick: bool = False,
    skip_cardio_train: bool = False,
) -> dict:
    """Run the 9-model benchmark, hyperparameter search, Youden threshold selection, and plots."""
    out_dir.mkdir(parents=True, exist_ok=True)
    n_boot = 200 if quick else BOOTSTRAP_RESAMPLES
    X, y, feature_names = load_framingham(framingham_csv)
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.20, random_state=seed, stratify=y)
    neg_pos_ratio = float((len(y_train) - y_train.sum()) / y_train.sum())

    model_rows = []
    test_probas: dict[str, np.ndarray] = {}
    for name, pipe in build_candidate_models(neg_pos_ratio, seed=seed, quick=quick):
        pipe.fit(X_train, y_train)
        proba = pipe.predict_proba(X_test)[:, 1]
        test_probas[name] = proba
        metrics = evaluate_predictions(y_test, proba, threshold=0.50)
        model_rows.append({"model": name, **_with_ci(metrics, y_test, proba, n_resamples=n_boot, seed=seed)})
    model_rows.sort(key=lambda r: r["roc_auc"], reverse=True)
    _write_csv(out_dir / "cardio_peer_metrics.csv", model_rows)

    cv = StratifiedKFold(n_splits=3 if quick else 5, shuffle=True, random_state=seed)
    lr_grid = GridSearchCV(
        _build_pipeline(LogisticRegression(max_iter=1000, random_state=seed), scale=True),
        {"clf__C": [0.01, 0.1] if quick else [0.01, 0.05, 0.1, 0.5, 1.0, 5.0],
         "clf__class_weight": ["balanced"] if quick else ["balanced", {0: 1, 1: 3}, {0: 1, 1: 4}],
         "clf__solver": ["liblinear"] if quick else ["liblinear", "lbfgs"]},
        scoring="roc_auc", cv=cv, n_jobs=-1,
    ).fit(X_train, y_train)

    xgb_grid = GridSearchCV(
        _build_pipeline(XGBClassifier(random_state=seed, eval_metric="logloss", n_jobs=1, verbosity=0), scale=False),
        {"clf__n_estimators": [50] if quick else [100, 200],
         "clf__max_depth": [3] if quick else [3, 4],
         "clf__learning_rate": [0.05] if quick else [0.03, 0.05],
         "clf__subsample": [0.8] if quick else [0.8, 1.0],
         "clf__scale_pos_weight": [neg_pos_ratio] if quick else [neg_pos_ratio * 0.8, neg_pos_ratio]},
        scoring="roc_auc", cv=cv, n_jobs=1,
    ).fit(X_train, y_train)

    lr_proba = lr_grid.best_estimator_.predict_proba(X_test)[:, 1]
    xgb_proba = xgb_grid.best_estimator_.predict_proba(X_test)[:, 1]

    if lr_grid.best_score_ >= xgb_grid.best_score_:
        best_name = "Tuned Logistic Regression"
        best_pipe = lr_grid.best_estimator_
        best_cv_auc = float(lr_grid.best_score_)
        best_params = lr_grid.best_params_
        best_proba = lr_proba
        feature_scores = best_pipe.named_steps["clf"].coef_[0]
        is_linear = True
    else:
        best_name = "Tuned XGBoost"
        best_pipe = xgb_grid.best_estimator_
        best_cv_auc = float(xgb_grid.best_score_)
        best_params = xgb_grid.best_params_
        best_proba = xgb_proba
        feature_scores = best_pipe.named_steps["clf"].feature_importances_
        is_linear = False

    # Select Youden's J threshold via out-of-fold predictions on X_train (no test leakage).
    oof_proba = cross_val_predict(best_pipe, X_train, y_train, cv=cv, method="predict_proba", n_jobs=-1)[:, 1]
    fpr_oof, tpr_oof, thresh_oof = roc_curve(y_train, oof_proba)
    youden_threshold = float(thresh_oof[int(np.argmax(tpr_oof - fpr_oof))])

    default_metrics = _with_ci(evaluate_predictions(y_test, best_proba, threshold=0.50), y_test, best_proba,
                               n_resamples=n_boot, seed=seed)
    youden_metrics = evaluate_predictions(y_test, best_proba, threshold=youden_threshold)

    cardio_rows = []
    if not skip_cardio_train and cardio_csv.exists():
        cardio_rows = benchmark_cardio_train(cardio_csv, seed=seed, quick=quick)
        _write_csv(out_dir / "cardio_train_metrics.csv", cardio_rows)

    summary = {
        "dataset": {
            "name": "Framingham teaching extract (likely from the NHLBI BioLINCC teaching dataset)",
            "path": _display_path(framingham_csv),
            "source_url": "https://raw.githubusercontent.com/sta210-sp20/datasets/master/framingham.csv",
            "target": "TenYearCHD (10-year incident coronary heart disease)",
            "n_total": int(len(y)),
            "n_train": int(len(y_train)),
            "n_test": int(len(y_test)),
            "positive_rate": round(float(y.mean()), 4),
        },
        "models": model_rows,
        "best_model": {
            "name": best_name,
            "selected_from": ["Tuned Logistic Regression", "Tuned XGBoost"],
            "selected_by": f"{cv.get_n_splits()}-fold stratified CV ROC-AUC on the training split",
            "cv_roc_auc": round(best_cv_auc, 4),
            "best_params": {k.removeprefix("clf__"): v for k, v in best_params.items()},
            "default_threshold_0_50": default_metrics,
            "youden_threshold": round(youden_threshold, 4),
            "youden_threshold_metrics": youden_metrics,
        },
        "cardio_train_comparison": cardio_rows,
    }
    (out_dir / "cardio_peer_benchmark.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8",
                                                        newline="\n")

    roc_entries = [
        ("Tuned Logistic Regression", lr_proba),
        ("Tuned XGBoost", xgb_proba),
        ("Extra Trees", test_probas["Extra Trees"]),
        ("Random Forest", test_probas["Random Forest"]),
        ("Support Vector Machine (RBF)", test_probas["Support Vector Machine (RBF)"]),
    ]
    _plot_results(
        out_dir, y_test, roc_entries, best_name, best_proba, youden_threshold,
        default_metrics, youden_metrics, feature_names, feature_scores, is_linear,
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Benchmark 9 ML models on the Framingham teaching extract (TenYearCHD).")
    ap.add_argument("--framingham", type=Path, default=DEFAULT_FRAMINGHAM)
    ap.add_argument("--cardio", type=Path, default=DEFAULT_CARDIO)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--quick", action="store_true", help="Fast smoke run for CI / unit tests")
    ap.add_argument("--no-cardio-train", action="store_true", help="Skip the cardio_train.csv comparison")
    args = ap.parse_args(argv)

    if not args.framingham.is_file():
        print(f"{args.framingham} not found; fetch it with: python3 data/prepare_framingham.py", file=sys.stderr)
        return 2
    summary = run_benchmark(
        framingham_csv=args.framingham,
        cardio_csv=args.cardio,
        out_dir=args.out,
        seed=args.seed,
        quick=args.quick,
        skip_cardio_train=args.no_cardio_train,
    )
    best = summary["best_model"]
    print(f"Best model: {best['name']} (CV ROC-AUC={best['cv_roc_auc']:.4f}, "
          f"Test ROC-AUC={best['default_threshold_0_50']['roc_auc']:.4f}, "
          f"Youden-threshold Recall={best['youden_threshold_metrics']['recall']:.4f} "
          f"at tau={best['youden_threshold']:.4f})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
