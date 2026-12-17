"""Stage 1 evidence: does every hospital, the small ones included, gain from the shared model?

    python experiments/benchmark.py                        # the committed experiments/out/benchmark.{json,png}
    python experiments/benchmark.py --quick                # a fast smoke run (CI)
    python experiments/benchmark.py --flower-python PY     # add FedAvg in Flower's simulator as a reference

It extends experiments/compare_engines.py (same production engine code, same configs and palette)
from "does Q-GADMM reach the centralized optimum" to "what does that optimum do for each site".
For every site it compares, on that site's own held-out rows:

    base rate         the site's training positive rate for every patient (the "predict the majority" bar)
    local-only        sklearn's default logistic regression (L2, C=1, untuned) on the site's own training rows
    shared            one model for every site: the mean of the sites' thetas after a Q-GADMM chain
                      (node/qgadmm/, b bits) over every site's training rows; no rows leave a site. At
                      consensus the thetas are equal; the JSON records, per split, whether the chain reached
                      it (max edge residual < epsilon) and how far apart the sites' thetas still were
    shared + calib.   the shared model with a local Platt recalibration (a, b in sigmoid(a*z + b), fit
                      in-sample on the site's own training rows): ranking unchanged, base rate the site's
    pooled (ref.)     the centralized optimum the chain is after: an unpenalized logistic regression on all
                      training rows pooled (which the network never does)

Metrics: balanced accuracy, sensitivity and specificity at 0.5, ROC-AUC, Brier score and log-loss. Plain
accuracy is kept in the JSON but rewards predicting "positive" for everyone at a 90-98% positive site.
Everything is over repeated random 70/30 splits; intervals are split-to-split variability (the
Nadeau-Bengio corrected resampled t: the splits reuse the same rows), not confidence about new patients or
new sites. Gains over local-only are paired per split. The worst site's gain (per split, min over sites)
comes with which site was worst and a no-effect reference (random sign flips of the per-site gains), since
a minimum of noisy differences is negative even when nothing changes. Two settings:

    natural    the five UCI heart-disease hospitals (data/slices/): real sites, 42-212 training rows,
               positive rates 0.36-0.98
    dirichlet  the Kaggle cardio data (data/cardio/), --cardio-rows rows per repetition dealt to
               --sites sites with Dirichlet(alpha) label skew (redrawn until every site has 30 rows, so the
               skew is conditioned on that), alpha swept from strong (0.1) to almost none (10)

Cardio features are z-scored with the training rows' statistics (pooled over sites), a public-data
convenience: a deployment fixes the scaling in the model's schema (as node/trainer.py does with clinical
ranges). With --flower-python, experiments/flower_fedavg.py runs FedAvg in Flower's simulator on the same
training rows (plain gradient descent, no penalty) and its global model is scored the same way (outside
reference; no Flower code here).
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import tempfile
import time
import warnings
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compare_engines as ce  # noqa: E402  (puts the repository root on sys.path)

import matplotlib.pyplot as plt  # noqa: E402
from scipy import stats  # noqa: E402
from sklearn.exceptions import ConvergenceWarning  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import roc_auc_score  # noqa: E402
from sklearn.model_selection import train_test_split  # noqa: E402

from node.assess.features import RAW, clean_mask, featurize as cardio_featurize  # noqa: E402
from node.config import load_config  # noqa: E402
from node.qgadmm.engine import QGADMMEngine  # noqa: E402
from node.qgadmm.scheduler import simulate  # noqa: E402
from node.qgadmm.state import ChainPosition  # noqa: E402
from node.trainer import featurize as uci_featurize, load_slice  # noqa: E402

ROOT = ce.ROOT
UCI_SITES = ("hospital-a", "hospital-b", "hospital-c", "hospital-d", "hospital-e")
METHODS = ("base_rate", "local", "shared", "shared_cal")  # every site can run these
ALL_METHODS = (*METHODS, "pooled", "fedavg")  # plus references: rows pooled centrally, FedAvg in Flower
LABELS = {"base_rate": "base rate (the site's positive rate for everyone)", "local": "local-only",
          "shared": "shared (Q-GADMM)", "shared_cal": "shared + local calibration",
          "pooled": "pooled rows, centralized (reference)", "fedavg": "FedAvg in Flower (reference)"}
COLOURS = {"base_rate": ce.INK, "local": ce.SAGE, "shared": ce.INDIGO, "shared_cal": ce.ORANGE, "pooled": ce.GOLD,
           "fedavg": ce.SKY}
METRICS = ("balanced_accuracy", "sensitivity", "specificity", "accuracy", "auc", "brier", "log_loss")
GAIN_METRICS = ("balanced_accuracy", "auc", "brier", "accuracy")
LOWER_BETTER = {"brier", "log_loss"}
TEST_FRACTION = 0.3


# -- data -------------------------------------------------------------------------------------


def uci_sites():
    """The five real hospitals: [(name, X, y)] with the node's own feature map."""
    out = []
    for name in UCI_SITES:
        X, y = uci_featurize(load_slice(ROOT / "data" / "slices" / f"{name}.csv"))
        out.append((name, X, y))
    return out


def cardio_pool():
    """The Kaggle cardio rows, cleaned and featurized as node/assess does (without its xgboost import)."""
    d = np.genfromtxt(ROOT / "data" / "cardio" / "cardio_train.csv", delimiter=";", names=True)
    cols = {k: d[k].astype(float) for k in RAW}
    cols["age"] = d["age"] / 365.25
    keep = clean_mask(cols)
    X = cardio_featurize({k: v[keep] for k, v in cols.items()})
    return X, d["cardio"].astype(int)[keep]


def dirichlet_sites(X, y, *, n_rows, n_sites, alpha, rng, min_rows=30):
    """n_rows sampled rows dealt to n_sites with Dirichlet(alpha) label skew (each class split by its own draw).

    Draws are repeated until every site has min_rows rows, so the realized skew is Dirichlet(alpha) conditioned
    on that: returns (sites, draws), draws counting the rejected ones too. Features are left raw; evaluate()
    standardizes them with training-row statistics only."""
    idx = rng.choice(len(y), n_rows, replace=False)
    Xs, ys = X[idx], y[idx]
    for draw in range(1, 1001):
        parts = [[] for _ in range(n_sites)]
        for c in (0, 1):
            rows = rng.permutation(np.flatnonzero(ys == c))
            cuts = (np.cumsum(rng.dirichlet([alpha] * n_sites))[:-1] * len(rows)).astype(int)
            for s, chunk in enumerate(np.split(rows, cuts)):
                parts[s].extend(chunk.tolist())
        if min(len(p) for p in parts) >= min_rows:
            return [(f"site-{s + 1}", Xs[p], ys[p]) for s, p in enumerate(parts)], draw
    raise RuntimeError(f"no Dirichlet({alpha}) draw gave every site {min_rows} rows")


def split(X, y, seed):
    strat = y if min(np.bincount(y, minlength=2)) >= 2 else None
    return train_test_split(X, y, test_size=TEST_FRACTION, random_state=seed, stratify=strat)


# -- models -----------------------------------------------------------------------------------


def smoothed_rate(y):
    return (y.sum() + 1.0) / (len(y) + 2.0)


def logit(p):
    return np.log(p / (1 - p))


def _quiet_fit(clf, X, y):
    with warnings.catch_warnings(), np.errstate(all="ignore"):  # macOS Accelerate matmul warnings
        warnings.simplefilter("ignore", ConvergenceWarning)
        warnings.filterwarnings("ignore", message="Unknown solver options")  # scipy vs sklearn's lbfgs options
        return clf.fit(X, y)


def fit_local(X, y):
    """The site alone: sklearn's default logistic regression (L2, C=1, untuned), or its smoothed base rate if it
    saw one class."""
    if len(np.unique(y)) < 2:
        b = logit(smoothed_rate(y))
        return lambda Z: np.full(len(Z), b)
    clf = _quiet_fit(LogisticRegression(max_iter=5000), X, y)

    def decision(Z):
        with np.errstate(all="ignore"):
            return clf.decision_function(Z)
    return decision


def fit_pooled(train):
    """Reference only (it pools rows, which the network never does): the centralized fit of the objective the
    chain minimizes, an unpenalized logistic regression on every site's training rows."""
    X = np.vstack([X for _, X, _ in train])
    y = np.concatenate([y for _, _, y in train])
    clf = _quiet_fit(LogisticRegression(C=1e6, max_iter=20000), X, y)
    return np.concatenate([clf.coef_[0], clf.intercept_])


def platt(z, y, C=1e3):
    """(a, b) minimizing the log-loss of sigmoid(a*z + b) on the site's own rows (a weak L2 keeps tiny sites
    finite). A site that saw one class, or whose fit would flip the ranking (a <= 0), only shifts its base rate."""
    if len(np.unique(y)) < 2:
        return 1.0, logit(smoothed_rate(y)) - logit(np.clip(1 / (1 + np.exp(-z)), 1e-6, 1 - 1e-6).mean())
    fit = _quiet_fit(LogisticRegression(C=C, max_iter=5000), z.reshape(-1, 1), y)
    if fit.coef_[0, 0] > 0:
        return float(fit.coef_[0, 0]), float(fit.intercept_[0])
    b = 0.0  # keep a = 1 and fit the intercept only (Newton on one convex variable)
    for _ in range(50):
        p = 1 / (1 + np.exp(-np.clip(z + b, -30, 30)))
        b -= ((p - y).sum() + b / C) / ((p * (1 - p)).sum() + 1 / C)
    return 1.0, float(b)


def score(z, y):
    """Metrics of logits z on held-out labels y. A constant "everyone is positive" model gets the site's positive
    rate as accuracy but 0.5 balanced accuracy and AUC, so balanced accuracy and AUC are the headline; Brier score
    and log-loss (lower is better) measure the probabilities, which calibration is about. Metrics that need both
    classes are NaN on a one-class test set."""
    z = np.asarray(z, dtype=float)
    p = 1 / (1 + np.exp(-np.clip(z, -30, 30)))  # clipped for the probabilities only: AUC needs every tie-break
    pred = z >= 0
    pos, neg = y == 1, y == 0
    sens = float(pred[pos].mean()) if pos.any() else math.nan
    spec = float((~pred[neg]).mean()) if neg.any() else math.nan
    pc = np.clip(p, 1e-15, 1 - 1e-15)
    return {"balanced_accuracy": (sens + spec) / 2, "sensitivity": sens, "specificity": spec,
            "accuracy": float(np.mean(pred == pos)),
            "auc": float(roc_auc_score(y, z)) if pos.any() and neg.any() else math.nan,
            "brier": float(np.mean((p - y) ** 2)),
            "log_loss": float(-np.mean(y * np.log(pc) + (1 - y) * np.log(1 - pc)))}


def run_chain(train, *, bits, rho, local_epochs, lr, rounds, epsilon, seed):
    """Q-GADMM over the sites' training rows (in process, the production engine). Returns the shared model, the
    mean of the sites' thetas (at consensus they are equal; short of it, one model every site can be scored with),
    and how far the chain got."""
    names = tuple(n for n, _, _ in train)
    engines = [QGADMMEngine(X, y, X[:1], y[:1], position=ChainPosition(names, n), rho=rho, alpha=1.0, bits=bits,
                            local_epochs=local_epochs, lr=lr, seed=seed + i)
               for i, (n, X, y) in enumerate(train)]
    t0 = time.time()
    res = simulate(engines, rounds, epsilon=epsilon)
    thetas = np.stack([e.theta for e in engines])
    theta = thetas.mean(0)
    info = {"rounds": res.final.round, "round_limit": rounds, "converged": res.converged_at is not None,
            "converged_at": res.converged_at, "max_residual": float(res.final.max_residual),
            "site_spread": float(np.abs(thetas - theta).max()),  # largest coordinate gap, site model vs shared
            "bytes": sum(r.payload_bytes for r in res.rounds), "seconds": round(time.time() - t0, 2)}
    return theta, info


def run_flower(train, python, rounds, workdir):
    sites, out = Path(workdir) / "sites.npz", Path(workdir) / "fedavg.npz"
    np.savez(sites, **{f"X_{i}": X for i, (_, X, _) in enumerate(train)},
             **{f"y_{i}": y for i, (_, _, y) in enumerate(train)})
    t0 = time.time()
    try:
        subprocess.run([python, "-I", str(Path(__file__).with_name("flower_fedavg.py")), str(sites), str(out),
                        "--rounds", str(rounds)], check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as exc:
        sys.stderr.write(exc.stderr or "")
        raise
    got = np.load(out)
    n = len(train)
    return got["w"], {"rounds": rounds, "bytes": int(2 * n * rounds * got["bytes_per_client_round"]),
                      "seconds": round(time.time() - t0, 2)}


# -- one setting, repeated splits -------------------------------------------------------------


def evaluate(make_sites, *, splits, chain_kw, standardize=False, flower_python=None, flower_rounds=50, log=print):
    """Per split: split every site, train every model, score each on every site's held-out rows.

    make_sites(s) -> (sites, draws). standardize: z-score features with the mean and spread of every site's
    training rows (held-out rows never enter them)."""
    per_split = []
    for s in range(splits):
        sites, draws = make_sites(s)
        parts = [(n, *split(X, y, seed=1000 + s)) for n, X, y in sites]
        if standardize:
            pooled = np.vstack([Xtr for _, Xtr, _, _, _ in parts])
            mu, sd = pooled.mean(0), pooled.std(0)
            sd = np.where(sd > 0, sd, 1.0)
            parts = [(n, (Xtr - mu) / sd, (Xte - mu) / sd, ytr, yte) for n, Xtr, Xte, ytr, yte in parts]
        train = [(n, Xtr, ytr) for n, Xtr, _, ytr, _ in parts]
        th, info = run_chain(train, seed=7 + s, **chain_kw)
        info["draws"] = draws
        pooled_th = fit_pooled(train)
        row = {"chain": info, "sites": {}}
        fed = None
        if flower_python:
            with tempfile.TemporaryDirectory() as tmp:
                fed, row["fedavg"] = run_flower(train, flower_python, flower_rounds, tmp)
        for n, Xtr, Xte, ytr, yte in parts:
            with np.errstate(all="ignore"):  # spurious macOS Accelerate matmul warnings (see node/trainer.py)
                z_tr, z_te = Xtr @ th[:-1] + th[-1], Xte @ th[:-1] + th[-1]
                z_local = fit_local(Xtr, ytr)(Xte)
                z_pool = Xte @ pooled_th[:-1] + pooled_th[-1]
                z_fed = Xte @ fed[:-1] + fed[-1] if fed is not None else None
            a, b = platt(z_tr, ytr)  # fit on the same training rows the shared model saw (in-sample)
            site = {"n_train": int(len(ytr)), "n_test": int(len(yte)), "positive_rate": float(np.mean(ytr)),
                    "test_one_class": bool(len(np.unique(yte)) < 2),
                    "base_rate": score(np.full(len(yte), logit(smoothed_rate(ytr))), yte),
                    "local": score(z_local, yte), "shared": score(z_te, yte),
                    "shared_cal": score(a * z_te + b, yte), "pooled": score(z_pool, yte)}
            if fed is not None:
                site["fedavg"] = score(z_fed, yte)
            row["sites"][n] = site
        per_split.append(row)
        log(f"    split {s + 1}/{splits}: chain {info['rounds']} rounds "
            f"({'converged' if info['converged'] else 'NOT converged'}), residual {info['max_residual']:.1e}, "
            f"site spread {info['site_spread']:.1e}, {info['bytes']:,} bytes, {info['seconds']}s")
    return summarize(per_split)


def ci(values, bounds=None, ratio=TEST_FRACTION / (1 - TEST_FRACTION)):
    """Mean and a split-to-split variability interval over repeated random splits of the same rows: the
    Nadeau-Bengio corrected resampled t (variance x (1/J + n_test/n_train)), because overlapping training sets make
    the splits correlated and a plain t-interval too narrow. Clipped to bounds. It describes these sites' rows
    resplit, not new patients or new sites; with fewer than 3 values there is no interval."""
    v = np.asarray([x for x in values if x is not None and not math.isnan(x)], dtype=float)
    if len(v) == 0:
        return {"mean": None, "lo": None, "hi": None, "n": 0}
    if len(v) < 3:
        return {"mean": float(v.mean()), "lo": None, "hi": None, "n": len(v)}
    h = stats.t.ppf(0.975, len(v) - 1) * math.sqrt((1 / len(v) + ratio) * v.var(ddof=1))
    lo, hi = v.mean() - h, v.mean() + h
    if bounds:
        lo, hi = max(lo, bounds[0]), min(hi, bounds[1])
    return {"mean": float(v.mean()), "lo": float(lo), "hi": float(hi), "n": len(v)}


def bounds_of(metric, gain=False):
    if metric == "log_loss":
        return None if gain else (0.0, math.inf)
    return (-1.0, 1.0) if gain else (0.0, 1.0)


def gain(m_score, local_score, metric):
    """Improvement over local-only: positive is better for every metric (Brier and log-loss reversed)."""
    d = m_score - local_score
    return -d if metric in LOWER_BETTER else d


def null_worst(gains, draws=2000, seed=0):
    """What "worst site's gain" looks like with no effect at all: flip the sign of every site's gain at random
    (method labels exchanged within a site and split) and take the mean over splits of the per-split minimum."""
    rng = np.random.default_rng(seed)
    G = np.asarray(gains, dtype=float)  # splits x sites, NaN where undefined
    sims = []
    for _ in range(draws):
        F = G * rng.choice((-1.0, 1.0), size=G.shape)
        per = [np.nanmin(r) for r in F if np.isfinite(r).any()]
        sims.append(np.mean(per) if per else math.nan)
    sims = np.asarray(sims)
    return {"mean": float(np.nanmean(sims)), "lo": float(np.nanpercentile(sims, 2.5)),
            "hi": float(np.nanpercentile(sims, 97.5))}


def summarize(per_split):
    first = next(iter(per_split[0]["sites"].values()))
    methods = [m for m in ALL_METHODS if m in first]
    names = list(per_split[0]["sites"])
    chains = [r["chain"] for r in per_split]
    out = {"splits": len(per_split), "sites": {}, "gain": {}, "worst_site_gain": {},
           "chain": {"converged": sum(c["converged"] for c in chains), "of": len(chains),
                     "round_limit": chains[0]["round_limit"],
                     "converged_at": [c["converged_at"] for c in chains],
                     "max_residual": [c["max_residual"] for c in chains],
                     "site_spread": [c["site_spread"] for c in chains],
                     "draws": [c["draws"] for c in chains],
                     **{k: float(np.mean([c[k] for c in chains])) for k in ("rounds", "bytes", "seconds")}}}
    for n in names:
        rows = [r["sites"][n] for r in per_split]
        out["sites"][n] = {"n_train": float(np.mean([r["n_train"] for r in rows])),
                           "n_test": float(np.mean([r["n_test"] for r in rows])),
                           "positive_rate": float(np.mean([r["positive_rate"] for r in rows])),
                           "test_one_class_splits": sum(r["test_one_class"] for r in rows),
                           **{m: {k: ci([r[m][k] for r in rows], bounds_of(k)) for k in METRICS} for m in methods}}
        out["gain"][n] = {m: {k: ci([gain(r[m][k], r["local"][k], k) for r in rows], bounds_of(k, True))
                              for k in GAIN_METRICS} for m in methods if m != "local"}
    for m in methods:
        if m == "local":
            continue
        out["worst_site_gain"][m] = {}
        for k in GAIN_METRICS:
            G, worst, who = [], [], {}
            for r in per_split:
                g = [gain(s[m][k], s["local"][k], k) for s in r["sites"].values()]
                G.append(g)
                ok = [(v, n) for v, n in zip(g, r["sites"]) if not math.isnan(v)]
                if ok:
                    v, n = min(ok)
                    worst.append(v)
                    who[n] = who.get(n, 0) + 1
                else:
                    worst.append(math.nan)
            out["worst_site_gain"][m][k] = {**ci(worst, bounds_of(k, True)), "worst_site": who,
                                            "no_effect": null_worst(G)}
    if "fedavg" in per_split[0]:
        out["fedavg_run"] = {k: float(np.mean([r["fedavg"][k] for r in per_split]))
                             for k in ("rounds", "bytes", "seconds")}
    return out


# -- figure ---------------------------------------------------------------------------------


def fmt(c, digits=3):
    if c["mean"] is None:
        return "n/a"
    if c["lo"] is None:
        return f"{c['mean']:.{digits}f} (n={c['n']}, no interval)"
    return f"{c['mean']:.{digits}f} [{c['lo']:.{digits}f}, {c['hi']:.{digits}f}]"


def _bars(ax, c):
    m = c["mean"]
    return (m - c["lo"] if c["lo"] is not None else 0.0), (c["hi"] - m if c["hi"] is not None else 0.0)


def plot(result, out: Path):
    natural, sweep = result["natural"], result["dirichlet"]
    first = next(iter(natural["sites"].values()))
    methods = [m for m in ("local", "shared", "shared_cal", "pooled", "fedavg") if m in first]
    fig, axes = plt.subplots(2, 2, figsize=(14, 9), dpi=150)
    fig.patch.set_facecolor(ce.CREAM)
    names = list(natural["sites"])
    panels = (("balanced_accuracy", "balanced accuracy (0.5 = predicting one class)"),
              ("auc", "ROC-AUC"), ("brier", "Brier score (lower is better)"))
    for ax, (metric, title) in zip(axes.flat, panels):
        ce.style(ax)
        width = 0.8 / len(methods)
        for j, m in enumerate(methods):
            xs, ys, lo, hi = [], [], [], []
            for i, n in enumerate(names):
                c = natural["sites"][n][m][metric]
                if c["mean"] is None:
                    continue
                xs.append(i + (j - (len(methods) - 1) / 2) * width)
                ys.append(c["mean"])
                a, b = _bars(ax, c)
                lo.append(a)
                hi.append(b)
            ax.errorbar(xs, ys, yerr=[lo, hi], fmt="o", color=COLOURS[m], markersize=5, capsize=3, label=LABELS[m])
        if metric == "brier":  # the base-rate model: the calibration bar a useful model has to clear
            for i, n in enumerate(names):
                v = natural["sites"][n]["base_rate"]["brier"]["mean"]
                ax.plot([i - 0.45, i + 0.45], [v, v], color=ce.INK, linewidth=0.8, linestyle=":",
                        label=LABELS["base_rate"] if i == 0 else None)
        else:
            ax.axhline(0.5, color=ce.INK, linewidth=0.8, linestyle=":")
        ax.set_xticks(range(len(names)))
        ax.set_xticklabels([f"{n.replace('hospital-', '')}\n{natural['sites'][n]['n_train']:.0f} train rows\n"
                            f"{natural['sites'][n]['positive_rate']:.2f} positive" for n in names], fontsize=7)
        ax.set_ylabel("held-out, mean over splits", color=ce.INK)
        ax.set_title(f"UCI hospitals, {natural['splits']} splits: {title}", color=ce.INDIGO, fontsize=10,
                     loc="left", fontweight="bold")
    axes[0, 0].legend(fontsize=7, loc="lower left")
    axes[1, 0].legend(fontsize=7, loc="upper left")
    ax = axes[1, 1]
    ce.style(ax)
    alphas = sorted(sweep, key=float)
    xs = [float(a) for a in alphas]
    ref = [sweep[a]["worst_site_gain"]["shared"]["balanced_accuracy"]["no_effect"] for a in alphas]
    ax.fill_between(xs, [r["lo"] for r in ref], [r["hi"] for r in ref], color=ce.INK, alpha=0.08,
                    label="no effect at all (sign-flip reference, balanced acc.)")
    lines = [("shared", "balanced_accuracy", "s-", "shared: balanced accuracy"),
             ("shared_cal", "balanced_accuracy", "s--", "shared + calibration: balanced accuracy"),
             ("shared", "auc", "o-", "shared (calibrated or not): AUC"),
             ("shared_cal", "brier", "^--", "shared + calibration: Brier (reversed)")]
    if "fedavg" in next(iter(sweep.values()))["worst_site_gain"]:
        lines += [("fedavg", "balanced_accuracy", "s:", "FedAvg in Flower: balanced accuracy")]
    for m, metric, mk, label in lines:
        cs = [sweep[a]["worst_site_gain"][m][metric] for a in alphas]
        pts = [(x, c) for x, c in zip(xs, cs) if c["mean"] is not None]
        ax.errorbar([p[0] for p in pts], [p[1]["mean"] for p in pts],
                    yerr=[[_bars(ax, p[1])[0] for p in pts], [_bars(ax, p[1])[1] for p in pts]],
                    fmt=mk, color=COLOURS[m], capsize=3, markersize=4, linewidth=1.2, label=label)
    ax.axhline(0, color=ce.INK, linewidth=0.8)
    ax.set_xscale("log")
    ax.set_xlabel("Dirichlet alpha (smaller = more label skew)", color=ce.INK)
    ax.set_ylabel("worst site's gain over local-only", color=ce.INK)
    ax.set_title("Kaggle cardio, label-skew sweep", color=ce.INDIGO, fontsize=10, loc="left", fontweight="bold")
    ax.legend(fontsize=6, loc="lower right")
    fig.tight_layout()
    fig.savefig(out, facecolor=ce.CREAM)
    plt.close(fig)


# -- main -----------------------------------------------------------------------------------


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=ROOT / "experiments" / "out")
    ap.add_argument("--splits", type=int, default=10, help="repeated random 70/30 splits per setting")
    ap.add_argument("--alphas", default="0.1,0.3,1,10", help="Dirichlet label-skew values for the cardio sweep")
    ap.add_argument("--sites", type=int, default=5, help="sites in the cardio sweep")
    ap.add_argument("--cardio-rows", type=int, default=6000, help="cardio rows sampled per repetition")
    ap.add_argument("--bits", type=int, default=2, help="Q-GADMM bits per coordinate (32: full precision)")
    ap.add_argument("--rounds", type=int, default=300, help="Q-GADMM round limit (stops early at consensus)")
    ap.add_argument("--flower-python", help="a Python with flwr[simulation]: adds FedAvg in Flower's simulator")
    ap.add_argument("--flower-rounds", type=int, default=50)
    ap.add_argument("--quick", action="store_true", help="2 splits, alphas 0.3 and 10, 1500 rows, 100 rounds")
    args = ap.parse_args(argv)
    if args.quick:
        args.splits, args.alphas, args.cardio_rows, args.rounds = 2, "0.3,10", 1500, 100
    args.out.mkdir(parents=True, exist_ok=True)
    cfg = load_config(ROOT / "config" / "hospital-a.yaml")  # the shipped ADMM settings
    t0 = time.time()

    print(f"natural: the five UCI hospitals, {args.splits} splits (rho={cfg.rho}, E={cfg.local_epochs}, b={args.bits})")
    uci = uci_sites()
    natural = evaluate(lambda s: (uci, 1), splits=args.splits, flower_python=args.flower_python,
                       flower_rounds=args.flower_rounds,
                       chain_kw={"bits": args.bits, "rho": cfg.rho, "local_epochs": cfg.local_epochs, "lr": cfg.lr,
                                 "rounds": args.rounds, "epsilon": cfg.epsilon})
    X, y = cardio_pool()
    sweep = {}
    for a in (float(v) for v in args.alphas.split(",")):
        print(f"dirichlet: alpha={a:g}, {args.sites} sites x {args.cardio_rows} cardio rows, {args.splits} splits")
        sweep[f"{a:g}"] = evaluate(
            lambda s, a=a: dirichlet_sites(X, y, n_rows=args.cardio_rows, n_sites=args.sites, alpha=a,
                                           rng=np.random.default_rng(10_000 * s + int(a * 100))),
            splits=args.splits, standardize=True, flower_python=args.flower_python, flower_rounds=args.flower_rounds,
            chain_kw={"bits": args.bits, "rho": 5.0, "local_epochs": 20, "lr": cfg.lr, "rounds": args.rounds,
                      "epsilon": cfg.epsilon})
    result = {"settings": {"splits": args.splits, "test_fraction": TEST_FRACTION, "bits": args.bits,
                           "rounds": args.rounds, "epsilon": cfg.epsilon,
                           "natural_chain": {"rho": cfg.rho, "local_epochs": cfg.local_epochs},
                           "dirichlet_chain": {"rho": 5.0, "local_epochs": 20}, "cardio_rows": args.cardio_rows,
                           "dirichlet_min_rows": 30, "sites": args.sites, "flower": bool(args.flower_python),
                           "flower_rounds": args.flower_rounds if args.flower_python else None,
                           "interval": "Nadeau-Bengio corrected resampled t over splits (split-to-split variability)"},
              "natural": natural, "dirichlet": sweep}

    print("\nchains (consensus: max edge residual below epsilon for 3 rounds):")
    for name, r in [("natural", natural)] + [(f"alpha={a}", r) for a, r in sweep.items()]:
        c = r["chain"]
        print(f"  {name:<11} converged {c['converged']}/{c['of']} within {c['round_limit']} rounds; final residual "
              f"{min(c['max_residual']):.1e}..{max(c['max_residual']):.1e}")
    print("\nper site, natural: balanced accuracy / AUC / Brier, and paired gain over local-only:")
    for n, s in natural["sites"].items():
        print(f"  {n:<11} {s['n_train']:>5.0f} rows, {s['positive_rate']:.2f} positive")
        for m in s:
            if m in LABELS:
                g = natural["gain"][n].get(m)
                print(f"    {m:<10} bal.acc {fmt(s[m]['balanced_accuracy'], 2)}  auc {fmt(s[m]['auc'], 2)}  "
                      f"brier {fmt(s[m]['brier'], 3)}" + (f"   gain: bal.acc {fmt(g['balanced_accuracy'], 3)} "
                                                           f"auc {fmt(g['auc'], 3)}" if g else ""))
    print("worst site's gain over local-only (no-effect reference in braces):")
    for name, r in [("natural", natural)] + [(f"alpha={a}", r) for a, r in sweep.items()]:
        for m in ("shared", "shared_cal"):
            g = r["worst_site_gain"][m]
            print(f"  {name:<11} {m:<10} " + "  ".join(
                f"{k} {fmt(g[k])} {{{g[k]['no_effect']['mean']:.3f}}}" for k in ("balanced_accuracy", "auc", "brier")))
    (args.out / "benchmark.json").write_text(json.dumps(result, indent=2) + "\n")
    plot(result, args.out / "benchmark.png")
    print(f"wrote benchmark.json, benchmark.png to {args.out} in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
