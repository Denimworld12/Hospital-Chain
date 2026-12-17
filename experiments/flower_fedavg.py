"""FedAvg in Flower's simulator: the outside reference for experiments/benchmark.py.

    <python with flwr[simulation]> experiments/flower_fedavg.py SITES.npz OUT.npz [--rounds 50] [--epochs 5]

Runs in its own environment (Flower pins web-server versions the node does not use), so
benchmark.py calls it as a subprocess with `--flower-python`. SITES.npz holds X_<i>, y_<i> for
each site's training rows. Every site is one Flower client that trains a logistic regression
(intercept last, like the MedChain linear model) by full-batch gradient descent on its own rows;
Flower's FedAvg strategy averages the clients' weights by their row counts each round. OUT.npz
gets the final global weights and the bytes a client sends per round (float64 weights).
This script uses only Flower's public API; nothing in it comes from Flower's examples.
"""

from __future__ import annotations

import argparse
import logging
import os

import numpy as np

os.environ.setdefault("RAY_DEDUP_LOGS", "0")


def sigmoid(z):
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30, 30)))


def local_train(w, X, y, epochs, lr):
    """Full-batch gradient descent on the mean log-loss, warm-started from the global weights."""
    Xb = np.hstack([X, np.ones((len(X), 1))])
    for _ in range(epochs):
        w = w - lr * Xb.T @ (sigmoid(Xb @ w) - y) / len(y)
    return w


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sites")
    ap.add_argument("out")
    ap.add_argument("--rounds", type=int, default=50)
    ap.add_argument("--epochs", type=int, default=5)
    ap.add_argument("--lr", type=float, default=0.5)
    args = ap.parse_args(argv)

    from flwr.client import ClientApp, NumPyClient
    from flwr.common import Context, ndarrays_to_parameters
    from flwr.server import ServerApp, ServerAppComponents, ServerConfig
    from flwr.server.strategy import FedAvg
    from flwr.simulation import run_simulation

    data = np.load(args.sites)
    n_sites = len([k for k in data.files if k.startswith("X_")])
    sites = [(data[f"X_{i}"], data[f"y_{i}"].astype(float)) for i in range(n_sites)]
    d = sites[0][0].shape[1] + 1
    final: dict = {}

    class Site(NumPyClient):
        def __init__(self, X, y):
            self.X, self.y = X, y

        def fit(self, parameters, config):
            return [local_train(parameters[0], self.X, self.y, args.epochs, args.lr)], len(self.y), {}

    def client_fn(context: Context):
        X, y = sites[int(context.node_config["partition-id"])]
        return Site(X, y).to_client()

    def keep(server_round, parameters, config):  # server side: remember the latest global model
        final["w"], final["round"] = np.asarray(parameters[0]).copy(), server_round
        return None

    def server_fn(context: Context):
        strategy = FedAvg(fraction_fit=1.0, fraction_evaluate=0.0, min_fit_clients=n_sites,
                          min_available_clients=n_sites, evaluate_fn=keep,
                          initial_parameters=ndarrays_to_parameters([np.zeros(d)]))
        return ServerAppComponents(strategy=strategy, config=ServerConfig(num_rounds=args.rounds))

    logging.getLogger("flwr").setLevel(logging.WARNING)
    run_simulation(server_app=ServerApp(server_fn=server_fn), client_app=ClientApp(client_fn=client_fn),
                   num_supernodes=n_sites, backend_config={"client_resources": {"num_cpus": 1}})
    if final.get("round") != args.rounds:
        raise SystemExit(f"Flower finished at round {final.get('round')}, expected {args.rounds}")
    np.savez(args.out, w=final["w"], rounds=args.rounds, bytes_per_client_round=8 * d)


if __name__ == "__main__":
    main()
