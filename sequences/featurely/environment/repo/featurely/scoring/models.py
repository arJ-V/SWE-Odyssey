"""Models the framework runs, loaded from their files in `models/` (ADR 0011).

Three kinds, each a small, fully specified function of a row of model inputs:

`logistic` (`models/<name>.json`, Growth's churn models): an intercept and one coefficient per input,

    score = 1 / (1 + exp(-(intercept + sum(coefficient[i] * input[i] for i in inputs))))

summed in the order of `inputs`, the order the model card lists them (the scores Growth audits were
computed in that order; float addition is not associative).

`scorecard` (`models/<name>.json`, e.g. basket propensity): points per input from bins, the total
mapped to a probability by the card's calibration,

    "bins": {"sessions_30d": [{"below": 3, "points": 0}, {"below": 10, "points": 12}, {"points": 25}]}
    score = 1 / (1 + exp(-(calibration.intercept + calibration.per_point * total_points)))

A bin list is read top down; the first bin whose `below` the input is under gives its points, the
last bin has no `below` and takes the rest.

`rule_pack` (`models/rules/<name>.yaml`, Risk's and customer care's rules as data): named rules over
the inputs, each with an action; a row's action is the most severe action of the rules that fire
(the pack's `actions`, least severe first), or the pack's `default`.

    rules:
      - name: heavy_refunder
        action: watch
        when: [{input: refunds_90d, op: ">=", value: 4}]

Every model names its inputs; a job checks them against its spec's inputs before reading anything,
so a model and a spec that disagree fail before a night's scores are half written.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import operator
from pathlib import Path

import yaml

from featurely.errors import UsageError

MODELS_DIR = Path("models")
RULES_PREFIX = "rules/"
KINDS = ("logistic", "scorecard", "rule_pack")
OPS = {">": operator.gt, ">=": operator.ge, "<": operator.lt, "<=": operator.le, "==": operator.eq,
       "!=": operator.ne}


class ModelError(UsageError):
    """A model file that cannot be used, or a row it cannot score."""


def _sigmoid(z: float) -> float:
    return 1.0 / (1.0 + math.exp(-z))


def _number(row: dict, name: str, model: str) -> float:
    if name not in row:
        raise ModelError(f"model {model}: the row has no input {name}")
    value = row[name]
    if value is None or isinstance(value, str):
        raise ModelError(f"model {model}: input {name} is {value!r}, not a number")
    return float(value)


# --- logistic ------------------------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class Logistic:
    name: str
    inputs: tuple[str, ...]
    intercept: float
    coefficients: dict
    status: str = ""
    digest: str = ""
    kind: str = "logistic"

    def linear(self, row: dict) -> float:
        return self.intercept + sum(self.coefficients[name] * _number(row, name, self.name) for name in self.inputs)

    def score(self, row: dict) -> float:
        """The probability of one row's inputs (every input present)."""
        return _sigmoid(self.linear(row))

    def explain(self, row: dict) -> dict:
        """Each input's contribution to the linear score, largest first, and the score."""
        parts = {name: self.coefficients[name] * _number(row, name, self.name) for name in self.inputs}
        return {"model": self.name, "intercept": self.intercept,
                "contributions": dict(sorted(parts.items(), key=lambda kv: -abs(kv[1]))),
                "linear": self.linear(row), "score": self.score(row)}

    def record(self, row_id: str, row: dict, id_column: str) -> dict:
        return {id_column: row_id, "score": self.score(row), "model": self.name}


def _logistic(name: str, data: dict, digest: str) -> Logistic:
    inputs = tuple(data.get("inputs") or ())
    coefficients = {k: float(v) for k, v in (data.get("coefficients") or {}).items()}
    if not inputs:
        raise ModelError(f"model {name}: no inputs")
    if set(inputs) != set(coefficients):
        raise ModelError(f"model {name}: inputs and coefficients differ: "
                         f"{sorted(set(inputs) ^ set(coefficients))}")
    if "intercept" not in data:
        raise ModelError(f"model {name}: no intercept")
    return Logistic(name=str(data.get("model") or name), inputs=inputs, intercept=float(data["intercept"]),
                    coefficients=coefficients, status=str(data.get("status") or ""), digest=digest)


# --- scorecard -----------------------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class Bin:
    below: float | None
    points: float


@dataclasses.dataclass(frozen=True)
class Scorecard:
    name: str
    inputs: tuple[str, ...]
    bins: dict
    intercept: float
    per_point: float
    status: str = ""
    digest: str = ""
    kind: str = "scorecard"

    def points(self, row: dict) -> dict[str, float]:
        out = {}
        for name in self.inputs:
            value = _number(row, name, self.name)
            for item in self.bins[name]:
                if item.below is None or value < item.below:
                    out[name] = item.points
                    break
        return out

    def score(self, row: dict) -> float:
        return _sigmoid(self.intercept + self.per_point * sum(self.points(row).values()))

    def explain(self, row: dict) -> dict:
        points = self.points(row)
        return {"model": self.name, "points": points, "total": sum(points.values()), "score": self.score(row)}

    def record(self, row_id: str, row: dict, id_column: str) -> dict:
        return {id_column: row_id, "score": self.score(row), "model": self.name}


def _scorecard(name: str, data: dict, digest: str) -> Scorecard:
    inputs = tuple(data.get("inputs") or ())
    raw_bins = data.get("bins") or {}
    if not inputs:
        raise ModelError(f"model {name}: no inputs")
    if set(inputs) != set(raw_bins):
        raise ModelError(f"model {name}: inputs and bins differ: {sorted(set(inputs) ^ set(raw_bins))}")
    bins = {}
    for input_name in inputs:
        items = raw_bins[input_name] or []
        parsed = [Bin(None if b.get("below") is None else float(b["below"]), float(b["points"])) for b in items]
        if not parsed or parsed[-1].below is not None:
            raise ModelError(f"model {name}: {input_name}'s last bin must have no `below` (it takes the rest)")
        edges = [b.below for b in parsed[:-1]]
        if any(b is None for b in edges) or edges != sorted(set(edges)):
            raise ModelError(f"model {name}: {input_name}'s bins must have increasing `below` edges")
        bins[input_name] = tuple(parsed)
    calibration = data.get("calibration") or {}
    if "intercept" not in calibration or "per_point" not in calibration:
        raise ModelError(f"model {name}: calibration needs intercept and per_point")
    return Scorecard(name=str(data.get("model") or name), inputs=inputs, bins=bins,
                     intercept=float(calibration["intercept"]), per_point=float(calibration["per_point"]),
                     status=str(data.get("status") or ""), digest=digest)


# --- rule packs ----------------------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class Condition:
    input: str
    op: str
    value: float

    def holds(self, row: dict, pack: str) -> bool:
        return OPS[self.op](_number(row, self.input, pack), self.value)

    def text(self) -> str:
        return f"{self.input} {self.op} {self.value:g}"


@dataclasses.dataclass(frozen=True)
class Rule:
    name: str
    action: str
    when: tuple[Condition, ...]
    reason: str = ""

    def fires(self, row: dict, pack: str) -> bool:
        return all(c.holds(row, pack) for c in self.when)


@dataclasses.dataclass(frozen=True)
class RulePack:
    name: str
    inputs: tuple[str, ...]
    rules: tuple[Rule, ...]
    actions: tuple[str, ...]
    default: str
    owner: str = ""
    status: str = ""
    digest: str = ""
    kind: str = "rule_pack"

    def fired(self, row: dict) -> list[Rule]:
        return [rule for rule in self.rules if rule.fires(row, self.name)]

    def decide(self, row: dict) -> tuple[str, list[str]]:
        fired = self.fired(row)
        if not fired:
            return self.default, []
        action = max((r.action for r in fired), key=self.actions.index)
        return action, [r.name for r in fired]

    def explain(self, row: dict) -> dict:
        action, names = self.decide(row)
        return {"pack": self.name, "action": action,
                "rules": [{"name": r.name, "action": r.action, "fires": r.fires(row, self.name),
                           "when": [c.text() for c in r.when], "reason": r.reason} for r in self.rules]}

    def record(self, row_id: str, row: dict, id_column: str) -> dict:
        action, names = self.decide(row)
        return {id_column: row_id, "action": action, "rules": names, "pack": self.name}


def _rule_pack(name: str, data: dict, digest: str) -> RulePack:
    inputs = tuple(data.get("inputs") or ())
    actions = tuple(data.get("actions") or ())
    default = str(data.get("default") or "")
    if not inputs or not actions:
        raise ModelError(f"rule pack {name}: needs inputs and actions")
    if default not in actions:
        raise ModelError(f"rule pack {name}: default {default!r} is not one of its actions {list(actions)}")
    rules, seen = [], set()
    for item in data.get("rules") or []:
        rule_name = str(item.get("name") or "")
        if not rule_name or rule_name in seen:
            raise ModelError(f"rule pack {name}: a rule has no name, or a name is used twice ({rule_name!r})")
        seen.add(rule_name)
        if item.get("action") not in actions:
            raise ModelError(f"rule pack {name}: rule {rule_name}'s action {item.get('action')!r} is not one of "
                             f"{list(actions)}")
        when = []
        for c in item.get("when") or []:
            if c.get("input") not in inputs:
                raise ModelError(f"rule pack {name}: rule {rule_name} reads {c.get('input')!r}, not an input")
            if c.get("op") not in OPS:
                raise ModelError(f"rule pack {name}: rule {rule_name}: unknown op {c.get('op')!r}")
            when.append(Condition(str(c["input"]), str(c["op"]), float(c["value"])))
        if not when:
            raise ModelError(f"rule pack {name}: rule {rule_name} has no conditions (it would always fire)")
        rules.append(Rule(rule_name, str(item["action"]), tuple(when), " ".join(str(item.get("reason") or "").split())))
    if not rules:
        raise ModelError(f"rule pack {name}: no rules")
    return RulePack(name=str(data.get("pack") or name), inputs=inputs, rules=tuple(rules), actions=actions,
                    default=default, owner=str(data.get("owner") or ""), status=str(data.get("status") or ""),
                    digest=digest)


# --- loading -------------------------------------------------------------------------------------------

def path_of(repo: Path, name: str) -> Path:
    """`churn_v4` -> models/churn_v4.json; `rules/refund_watch` -> models/rules/refund_watch.yaml."""
    if name.startswith(RULES_PREFIX):
        return Path(repo) / MODELS_DIR / f"{name}.yaml"
    return Path(repo) / MODELS_DIR / f"{name}.json"


def names(repo: Path) -> list[str]:
    top = Path(repo) / MODELS_DIR
    out = sorted(p.stem for p in top.glob("*.json"))
    out += sorted(RULES_PREFIX + p.stem for p in (top / "rules").glob("*.yaml"))
    return out


def load(repo: Path, name: str):
    """The model `name` (see path_of), by its kind."""
    if "/" in name and not name.startswith(RULES_PREFIX) or ".." in name:
        raise ModelError(f"model {name!r}: a model is models/<name>.json or models/rules/<name>.yaml")
    path = path_of(repo, name)
    if not path.is_file():
        raise ModelError(f"no model {name!r} ({path.relative_to(repo).as_posix()}); models: "
                         f"{', '.join(names(repo)) or 'none'}")
    text = path.read_text(encoding="utf-8")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    data = yaml.safe_load(text) if path.suffix == ".yaml" else json.loads(text)
    if not isinstance(data, dict):
        raise ModelError(f"model {name}: not a mapping")
    kind = data.get("kind") or ("rule_pack" if path.suffix == ".yaml" else "logistic")
    if kind not in KINDS:
        raise ModelError(f"model {name}: kind {kind!r} is not one of {', '.join(KINDS)}")
    if (kind == "rule_pack") != name.startswith(RULES_PREFIX):
        raise ModelError(f"model {name}: rule packs live in models/rules/, other models in models/")
    return {"logistic": _logistic, "scorecard": _scorecard, "rule_pack": _rule_pack}[kind](
        name.removeprefix(RULES_PREFIX), data, digest)


def check_inputs(model, spec) -> None:
    """The model's inputs are all inputs of the spec (a spec may give more, e.g. for a report)."""
    missing = [name for name in model.inputs if name not in spec.names]
    if missing:
        raise ModelError(f"model {model.name} takes {', '.join(missing)}, which spec {spec.name} does not give")
