"""ModelSpec: which model the ADMM engines train, as one value every hospital of a network shares.

A spec names an architecture (`linear` or `mlp`), the task (its loss and output type), the
feature schema and how the parameters start. The engines only ever see the model as one flat
float64 vector theta (torch's parameters_to_vector order), so a new architecture needs no
change to the quantizer, the wire format or the scheduler.

    linear   torch.nn.Linear(n_features, 1): theta = [weights..., bias], starts at zero.
             The default: the original 16-parameter logistic regression, bit for bit.
    mlp      Linear(n_features, h) -> ReLU -> Linear(h, 1) per hidden width h. It cannot start
             at zero (every hidden unit would stay identical), so it starts from a seeded draw
             that is the same on every hospital: theta, theta_hat and the mirrors of the
             neighbours all begin at that one vector.

`hash(n_features)` is a fingerprint of everything that decides what theta means. Every
/update and /snapshot carries it in the signed X-MedChain-Model header and a receiver whose
own hash differs rejects the packet, so two hospitals with different models never mix weights.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

import numpy as np

LOGISTIC = "logistic"  # binary label: BCE on a logit; the output is a probability
LINEAR = "linear"  # real-valued label: squared error; the output is the value itself
TASKS = {LOGISTIC: "probability", LINEAR: "value"}

LINEAR_MODEL = "linear"
MLP_MODEL = "mlp"
ARCHITECTURES = (LINEAR_MODEL, MLP_MODEL)
MLP_HIDDEN = (32,)  # the shipped MLP: 15 features -> 32 -> 1 is 545 parameters


@dataclass(frozen=True)
class ModelSpec:
    architecture: str = LINEAR_MODEL
    task: str = LOGISTIC
    hidden: tuple[int, ...] = ()  # hidden layer widths (mlp only)
    features: tuple[str, ...] | None = None  # feature schema, in column order; None: what the trainer builds
    init_seed: int = 0  # mlp: the shared starting point (the same on every hospital)
    schema: str | None = None  # the data contract's `name:hash` (node/data.py schema_id); None: unspecified

    def __post_init__(self):
        if self.architecture not in ARCHITECTURES:
            raise ValueError(f"unknown model {self.architecture!r}; use one of {list(ARCHITECTURES)}")
        if self.task not in TASKS:
            raise ValueError(f"unknown task {self.task!r}")
        if self.architecture == LINEAR_MODEL and self.hidden:
            raise ValueError("the linear model has no hidden layers")
        if self.architecture == MLP_MODEL and (not self.hidden or any(int(h) < 1 for h in self.hidden)):
            raise ValueError(f"an mlp needs at least one hidden width >= 1, got {self.hidden}")

    @property
    def output(self) -> str:
        return TASKS[self.task]

    def _widths(self, n_features: int) -> list[int]:
        return [int(n_features), *(int(h) for h in self.hidden), 1]

    def n_params(self, n_features: int) -> int:
        w = self._widths(n_features)
        return sum(a * b + b for a, b in zip(w, w[1:]))

    def build(self, n_features: int):
        """A float64 torch module whose parameters, flattened in order, are theta."""
        import torch

        if self.features is not None and len(self.features) != n_features:
            raise ValueError(f"the model's feature schema has {len(self.features)} columns, the data has {n_features}")
        w = self._widths(n_features)
        layers: list = []
        for i, (a, b) in enumerate(zip(w, w[1:])):
            if i:
                layers.append(torch.nn.ReLU())
            layers.append(torch.nn.Linear(a, b, dtype=torch.float64))
        return layers[0] if len(layers) == 1 else torch.nn.Sequential(*layers)

    def initial_theta(self, n_features: int) -> np.ndarray:
        """Where every hospital starts: zero for the linear model; a seeded uniform(+-1/sqrt(fan_in))
        draw of the weights (biases zero) for the mlp, in parameters_to_vector order."""
        if self.architecture == LINEAR_MODEL:
            return np.zeros(self.n_params(n_features), dtype=np.float64)
        rng = np.random.default_rng(self.init_seed)
        parts = []
        w = self._widths(n_features)
        for a, b in zip(w, w[1:]):
            bound = 1.0 / np.sqrt(a)
            parts += [rng.uniform(-bound, bound, a * b), np.zeros(b)]
        return np.concatenate(parts).astype(np.float64)

    def describe(self, n_features: int) -> dict:
        """Everything that decides what theta means, as plain JSON (the input to `hash`)."""
        return {"architecture": self.architecture, "task": self.task, "output": self.output,
                "layers": self._widths(n_features), "d": self.n_params(n_features),
                "features": list(self.features) if self.features is not None else None,
                **({"schema": self.schema} if self.schema else {}),
                "init": "zeros" if self.architecture == LINEAR_MODEL else f"uniform-fan-in/seed={self.init_seed}"}

    def hash(self, n_features: int) -> str:
        blob = json.dumps(self.describe(n_features), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(blob.encode()).hexdigest()[:32]


def get_spec(name: str = LINEAR_MODEL, task: str = LOGISTIC) -> ModelSpec:
    """The shipped spec for a config's `model:` value."""
    if name == LINEAR_MODEL:
        return ModelSpec(LINEAR_MODEL, task)
    if name == MLP_MODEL:
        return ModelSpec(MLP_MODEL, task, hidden=MLP_HIDDEN)
    raise ValueError(f"unknown model {name!r}; use one of {list(ARCHITECTURES)}")
