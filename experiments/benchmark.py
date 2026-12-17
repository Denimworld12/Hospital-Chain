"""Stage 1 evidence: does every hospital, the small ones included, gain from the shared model?

    python experiments/benchmark.py                        # the committed experiments/out/benchmark.{json,png}
    python experiments/benchmark.py --quick                # a fast smoke run (CI)
    python experiments/benchmark.py --flower-python PY     # add FedAvg in Flower's simulator as a reference

It extends experiments/compare_engines.py (same production engine code, same configs and palette)
from "does Q-GADMM reach the centralized optimum" to "what does that optimum do for each site".
For every site it compares three models on that site's own held-out rows:

    local-only        a logistic regression trained on the site's own training rows only
    shared            the model the site holds after a Q-GADMM chain (node/qgadmm/, b bits) over
                      every site's training rows; no rows leave a site
    shared + calib.   the shared model with a local Platt recalibration (a, b in sigmoid(a*z + b),
                      fit on the site's own training rows): ranking unchanged, base rate the site's

over repeated random 70/30 splits, with 95% t-intervals across splits. The headline number is the
worst site's gain: per split, min over sites of (model - local-only), the "small hospital benefits"
claim made measurable. Two settings:

    natural    the five UCI heart-disease hospitals (data/slices/): real sites, 42-212 training rows,
               positive rates 0.36-0.98
    dirichlet  the Kaggle cardio data (data/cardio/), --cardio-rows rows per repetition dealt to
               --sites sites with Dirichlet(alpha) label skew, alpha swept from strong (0.1) to
               almost none (10)

Cardio features are z-scored with the pooled sample's statistics, a public-data convenience: a
deployment fixes the scaling in the model's schema (as node/trainer.py does with clinical ranges).
With --flower-python, experiments/flower_fedavg.py runs FedAvg in Flower's simulator on the same
training rows and its global model is scored the same way (outside reference; no Flower code here).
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
METHODS = ("local", "shared", "shared_cal")
LABELS = {"local": "local-only", "shared": "shared (Q-GADMM)", "shared_cal": "shared + local calibration",
          "fedavg": "FedAvg in Flower (reference)"}
COLOURS = {"local": ce.SAGE, "shared": ce.INDIGO, "shared_cal": ce.ORANGE, "fedavg": ce.SKY}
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
    """n_rows sampled rows dealt to n_sites with Dirichlet(alpha) label skew (each class split by its own draw)."""
    idx = rng.choice(len(y), n_rows, replace=False)
    Xs, ys = X[idx], y[idx]
    Xs = (Xs - Xs.mean(0)) / np.where(Xs.std(0) > 0, Xs.std(0), 1.0)
    for _ in range(1000):
        parts = [[] for _ in range(n_sites)]
        for c in (0, 1):
            rows = rng.permutation(np.flatnonzero(ys == c))
            cuts = (np.cumsum(rng.dirichlet([alpha] * n_sites))[:-1] * len(rows)).astype(int)
            for s, chunk in enumerate(np.split(rows, cuts)):
                parts[s].extend(chunk.tolist())
        if min(len(p) for p in parts) >= min_rows:
            return [(f"site-{s + 1}", Xs[p], ys[p]) for s, p in enumerate(parts)]
    raise RuntimeError(f"no Dirichlet({alpha}) draw gave every site {min_rows} rows")


def split(X, y, seed):
    strat = y if min(np.bincount(y, minlength=2)) >= 2 else None
    return train_test_split(X, y, test_size=TEST_FRACTION, random_state=seed, stratify=strat)


# -- models -----------------------------------------------------------------------------------


def smoothed_rate(y):
    return (y.sum() + 1.0) / (len(y) + 2.0)


def logit(p):
    return np.log(p / (1 - p))


def fit_local(X, y):
    """The site alone: a regularized logistic regression, or its (smoothed) base rate if it saw one class."""
    if len(np.unique(y)) < 2:
        b = logit(smoothed_rate(y))
        return lambda Z: np.full(len(Z), b)
    with warnings.catch_warnings(), np.errstate(all="ignore"):
        warnings.simplefilter("ignore", ConvergenceWarning)
        warnings.filterwarnings("ignore", message="Unknown solver options")  # scipy vs sklearn's lbfgs options
        clf = LogisticRegression(max_iter=5000).fit(X, y)

    def decision(Z):
        with np.errstate(all="ignore"):
            return clf.decision_function(Z)
    return decision


def platt(z, y, C=1e3):
    """(a, b) minimizing the log-loss of sigmoid(a*z + b) on the site's own rows (a weak L2 keeps tiny sites
    finite). A site that saw one class, or whose fit would flip the ranking (a <= 0), only shifts its base rate."""
    if len(np.unique(y)) < 2:
        return 1.0, logit(smoothed_rate(y)) - logit(np.clip(1 / (1 + np.exp(-z)), 1e-6, 1 - 1e-6).mean())
    with warnings.catch_warnings(), np.errstate(all="ignore"):  # macOS Accelerate matmul warnings
        warnings.simplefilter("ignore", ConvergenceWarning)
        warnings.filterwarnings("ignore", message="Unknown solver options")
        fit = LogisticRegression(C=C, max_iter=5000).fit(z.reshape(-1, 1), y)
        if fit.coef_[0, 0] > 0:
            return float(fit.coef_[0, 0]), float(fit.intercept_[0])
        b = 0.0  # keep a = 1 and fit the intercept only (Newton on one convex variable)
        for _ in range(50):
            p = 1 / (1 + np.exp(-np.clip(z + b, -30, 30)))
            b -= ((p - y).sum() + b / C) / ((p * (1 - p)).sum() + 1 / C)
    return 1.0, float(b)


def score(z, y):
    """Accuracy at 0.5 and ROC-AUC (NaN when the held-out rows have one class) of logits z."""
    auc = float(roc_auc_score(y, z)) if len(np.unique(y)) == 2 else math.nan
    return {"accuracy": float(np.mean((z >= 0).astype(int) == y)), "auc": auc}


def run_chain(train, *, bits, rho, local_epochs, lr, rounds, epsilon, seed):
    """Q-GADMM over the sites' training rows (in process, the production engine); each site's own theta."""
    names = tuple(n for n, _, _ in train)
    engines = [QGADMMEngine(X, y, X[:1], y[:1], position=ChainPosition(names, n), rho=rho, alpha=1.0, bits=bits,
                            local_epochs=local_epochs, lr=lr, seed=seed + i)
               for i, (n, X, y) in enumerate(train)]
    t0 = time.time()
    res = simulate(engines, rounds, epsilon=epsilon)
    info = {"rounds": res.final.round, "converged_at": res.converged_at, "max_residual": res.final.max_residual,
            "bytes": sum(r.payload_bytes for r in res.rounds), "seconds": round(time.time() - t0, 2)}
    return {e.pos.node_id: e.theta.copy() for e in engines}, info


def run_flower(train, python, rounds, workdir):
    sites, out = Path(workdir) / "sites.npz", Path(workdir) / "fedavg.npz"
    np.savez(sites, **{f"X_{i}": X for i, (_, X, _) in enumerate(train)},
             **{f"y_{i}": y for i, (_, _, y) in enumerate(train)})
    t0 = time.time()
    subprocess.run([python, "-I", str(Path(__file__).with_name("flower_fedavg.py")), str(sites), str(out),
                    "--rounds", str(rounds)], check=True, capture_output=True, text=True)
    got = np.load(out)
    n = len(train)
    return got["w"], {"rounds": rounds, "bytes": int(2 * n * rounds * got["bytes_per_client_round"]),
                      "seconds": round(time.time() - t0, 2)}


# -- one setting, repeated splits -------------------------------------------------------------


def evaluate(make_sites, *, splits, chain_kw, flower_python=None, flower_rounds=50, log=print):
    """Per split: split every site, train local / shared / calibrated (/ FedAvg), score on held-out rows."""
    per_split = []
    for s in range(splits):
        sites = make_sites(s)
        parts = [(n, *split(X, y, seed=1000 + s)) for n, X, y in sites]
        train = [(n, Xtr, ytr) for n, Xtr, _, ytr, _ in parts]
        thetas, info = run_chain(train, seed=7 + s, **chain_kw)
        row = {"chain": info, "sites": {}}
        fed = None
        if flower_python:
            with tempfile.TemporaryDirectory() as tmp:
                fed, row["fedavg"] = run_flower(train, flower_python, flower_rounds, tmp)
        for n, Xtr, Xte, ytr, yte in parts:
            th = thetas[n]
            with np.errstate(all="ignore"):  # spurious macOS Accelerate matmul warnings (see node/trainer.py)
                z_tr, z_te = Xtr @ th[:-1] + th[-1], Xte @ th[:-1] + th[-1]
                z_fed = Xte @ fed[:-1] + fed[-1] if fed is not None else None
                z_local = fit_local(Xtr, ytr)(Xte)
            a, b = platt(z_tr, ytr)
            site = {"n_train": int(len(ytr)), "n_test": int(len(yte)), "positive_rate": float(np.mean(ytr)),
                    "local": score(z_local, yte), "shared": score(z_te, yte),
                    "shared_cal": score(a * z_te + b, yte)}
            if fed is not None:
                site["fedavg"] = score(z_fed, yte)
            row["sites"][n] = site
        per_split.append(row)
        log(f"    split {s + 1}/{splits}: chain {info['rounds']} rounds, residual {info['max_residual']:.1e}, "
            f"{info['bytes']:,} bytes, {info['seconds']}s")
    return summarize(per_split)


def ci(values):
    v = np.asarray([x for x in values if not math.isnan(x)], dtype=float)
    if len(v) == 0:
        return {"mean": None, "lo": None, "hi": None, "n": 0}
    if len(v) == 1:
        return {"mean": float(v[0]), "lo": None, "hi": None, "n": 1}
    h = stats.t.ppf(0.975, len(v) - 1) * v.std(ddof=1) / math.sqrt(len(v))
    return {"mean": float(v.mean()), "lo": float(v.mean() - h), "hi": float(v.mean() + h), "n": len(v)}


def summarize(per_split):
    methods = [m for m in (*METHODS, "fedavg") if m in next(iter(per_split[0]["sites"].values()))]
    names = list(per_split[0]["sites"])
    out = {"sites": {}, "worst_site_gain": {}, "chain": {}, "splits": len(per_split)}
    for n in names:
        rows = [r["sites"][n] for r in per_split]
        out["sites"][n] = {"n_train": ci([r["n_train"] for r in rows])["mean"],
                           "positive_rate": ci([r["positive_rate"] for r in rows])["mean"],
                           **{m: {k: ci([r[m][k] for r in rows]) for k in ("accuracy", "auc")} for m in methods}}
    for m in methods:
        if m == "local":
            continue
        out["worst_site_gain"][m] = {}
        for k in ("accuracy", "auc"):
            worst = []
            for r in per_split:
                gains = [s[m][k] - s["local"][k] for s in r["sites"].values()
                         if not (math.isnan(s[m][k]) or math.isnan(s["local"][k]))]
                worst.append(min(gains) if gains else math.nan)
            out["worst_site_gain"][m][k] = ci(worst)
    for key in ("rounds", "bytes", "seconds", "max_residual"):
        out["chain"][key] = ci([r["chain"][key] for r in per_split])["mean"]
    if "fedavg" in per_split[0]:
        out["fedavg_run"] = {k: ci([r["fedavg"][k] for r in per_split])["mean"] for k in ("rounds", "bytes", "seconds")}
    return out


# -- figure ---------------------------------------------------------------------------------


def fmt(c, digits=3):
    if c["mean"] is None:
        return "n/a"
    if c["lo"] is None:
        return f"{c['mean']:.{digits}f}"
    return f"{c['mean']:.{digits}f} [{c['lo']:.{digits}f}, {c['hi']:.{digits}f}]"


def plot(result, out: Path):
    natural, sweep = result["natural"], result["dirichlet"]
    methods = [m for m in (*METHODS, "fedavg") if m in next(iter(natural["sites"].values()))]
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.8), dpi=150, gridspec_kw={"width_ratios": [1.3, 1.3, 1]})
    fig.patch.set_facecolor(ce.CREAM)
    names = list(natural["sites"])
    for ax, metric in zip(axes[:2], ("auc", "accuracy")):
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
                lo.append(c["mean"] - (c["lo"] if c["lo"] is not None else c["mean"]))
                hi.append((c["hi"] if c["hi"] is not None else c["mean"]) - c["mean"])
            ax.errorbar(xs, ys, yerr=[lo, hi], fmt="o", color=COLOURS[m], markersize=5, capsize=3, label=LABELS[m])
        ax.set_xticks(range(len(names)))
        ax.set_xticklabels([f"{n.replace('hospital-', '')}\n{natural['sites'][n]['n_train']:.0f} rows\n"
                            f"{natural['sites'][n]['positive_rate']:.2f} pos." for n in names], fontsize=7)
        ax.set_ylabel(f"held-out {'ROC-AUC' if metric == 'auc' else 'accuracy'} (95% CI)", color=ce.INK)
        ax.set_title(f"UCI hospitals, {natural['splits']} splits: {metric.upper() if metric == 'auc' else metric}",
                     color=ce.INDIGO, fontsize=10, loc="left", fontweight="bold")
    axes[0].legend(fontsize=7, loc="lower left")
    ax = axes[2]
    ce.style(ax)
    alphas = sorted(sweep, key=float)
    fed = "fedavg" in next(iter(sweep.values()))["worst_site_gain"]
    # calibration is monotone, so it never changes AUC: one AUC line for the shared model
    lines = [("shared", "auc", "o-", "shared, with or without calibration: AUC"),
             ("shared", "accuracy", "s--", "shared (Q-GADMM): accuracy"),
             ("shared_cal", "accuracy", "s--", "shared + local calibration: accuracy")]
    if fed:
        lines += [("fedavg", "auc", "o:", "FedAvg in Flower: AUC"),
                  ("fedavg", "accuracy", "s:", "FedAvg in Flower: accuracy")]
    for m, metric, mk, label in lines:
        cs = [sweep[a]["worst_site_gain"][m][metric] for a in alphas]
        pts = [(float(a), c) for a, c in zip(alphas, cs) if c["mean"] is not None]
        ax.errorbar([p[0] for p in pts], [p[1]["mean"] for p in pts],
                    yerr=[[p[1]["mean"] - (p[1]["lo"] if p[1]["lo"] is not None else p[1]["mean"]) for p in pts],
                          [(p[1]["hi"] if p[1]["hi"] is not None else p[1]["mean"]) - p[1]["mean"] for p in pts]],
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
    natural = evaluate(lambda s: uci, splits=args.splits, flower_python=args.flower_python,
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
            splits=args.splits, flower_python=args.flower_python, flower_rounds=args.flower_rounds,
            chain_kw={"bits": args.bits, "rho": 5.0, "local_epochs": 20, "lr": cfg.lr, "rounds": args.rounds,
                      "epsilon": cfg.epsilon})
    result = {"settings": {"splits": args.splits, "test_fraction": TEST_FRACTION, "bits": args.bits,
                           "rounds": args.rounds, "natural_chain": {"rho": cfg.rho, "local_epochs": cfg.local_epochs},
                           "dirichlet_chain": {"rho": 5.0, "local_epochs": 20}, "cardio_rows": args.cardio_rows,
                           "sites": args.sites, "flower": bool(args.flower_python),
                           "flower_rounds": args.flower_rounds if args.flower_python else None},
              "natural": natural, "dirichlet": sweep}

    print("\nper site, natural (mean [95% CI] over splits):")
    for n, s in natural["sites"].items():
        print(f"  {n:<11} {s['n_train']:>5.0f} rows  " + "  ".join(
            f"{m}: acc {fmt(s[m]['accuracy'], 2)} auc {fmt(s[m]['auc'], 2)}" for m in s if m in LABELS))
    print("worst site's gain over local-only:")
    for name, r in [("natural", natural)] + [(f"alpha={a}", r) for a, r in sweep.items()]:
        print(f"  {name:<11} " + "  ".join(f"{m}: acc {fmt(g['accuracy'])} auc {fmt(g['auc'])}"
                                            for m, g in r["worst_site_gain"].items()))
    (args.out / "benchmark.json").write_text(json.dumps(result, indent=2) + "\n")
    plot(result, args.out / "benchmark.png")
    print(f"wrote benchmark.json, benchmark.png to {args.out} in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
