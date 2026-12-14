"""The churn model: a logistic regression over the export's columns (models/churn_v4.json)."""

from __future__ import annotations

import dataclasses
import json
import math
from pathlib import Path


@dataclasses.dataclass(frozen=True)
class Model:
    name: str
    inputs: tuple[str, ...]
    intercept: float
    coefficients: dict

    def score(self, row: dict) -> float:
        """The churn probability of one customer's inputs (every input present)."""
        z = self.intercept + sum(self.coefficients[name] * float(row[name]) for name in self.inputs)
        return 1.0 / (1.0 + math.exp(-z))


def load(path: Path) -> Model:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return Model(name=data["model"], inputs=tuple(data["inputs"]), intercept=float(data["intercept"]),
                 coefficients={k: float(v) for k, v in data["coefficients"].items()})
