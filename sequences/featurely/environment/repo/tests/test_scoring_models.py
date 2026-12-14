"""Models the scoring framework runs (ADR 0011): logistic models follow their model card to the last
bit, scorecards bin and calibrate, rule packs decide by severity; every model in models/ loads."""

import json
import math
import random

import pytest
import yaml

from featurely import config
from featurely.scoring import models
from featurely.scoring.models import ModelError

REPO = config.REPO
CHURN_INPUTS = ("avg_basket_usd", "days_since_last_order", "sessions_30d", "has_support_ticket_90d", "refunds_90d")


def churn_rows(n=300, seed=11):
    rng = random.Random(seed)
    for _ in range(n):
        yield {"avg_basket_usd": float(f"{rng.uniform(0, 160):.2f}"), "days_since_last_order": rng.randint(0, 180),
               "sessions_30d": rng.randint(0, 60), "has_support_ticket_90d": rng.randint(0, 1),
               "refunds_90d": rng.randint(0, 9)}


def reference_score(data: dict, row: dict) -> float:
    """The model card's formula as Growth's scorers have always computed it: the intercept plus
    Python's sum() of the terms in the card's order (sum() of floats is compensated since 3.12, so a
    hand-written loop of additions is not the same float)."""
    z = data["intercept"] + sum(data["coefficients"][name] * float(row[name]) for name in data["inputs"])
    return 1.0 / (1.0 + math.exp(-z))


@pytest.mark.parametrize("name", ["churn_v3", "churn_v4"])
def test_logistic_scores_follow_the_model_card_to_the_bit(name):
    """Same float for the same row as the card's formula: same order of terms, same arithmetic."""
    ours = models.load(REPO, name)
    data = json.loads((REPO / "models" / f"{name}.json").read_text())
    assert ours.kind == "logistic" and ours.inputs == CHURN_INPUTS == tuple(data["inputs"])
    for row in churn_rows():
        assert ours.score(row) == reference_score(data, row)
        # The same row as the nightly export printed it (strings) scores the same.
        assert ours.score({k: float(str(v)) for k, v in row.items()}) == ours.score(row)


def test_logistic_explain_adds_up():
    model = models.load(REPO, "churn_v4")
    row = next(churn_rows(1, seed=3))
    explained = model.explain(row)
    assert explained["linear"] == pytest.approx(explained["intercept"] + sum(explained["contributions"].values()))
    assert explained["score"] == model.score(row)
    sizes = [abs(v) for v in explained["contributions"].values()]
    assert sizes == sorted(sizes, reverse=True)


def test_logistic_refuses_a_row_without_an_input():
    model = models.load(REPO, "churn_v4")
    row = next(churn_rows(1))
    del row["refunds_90d"]
    with pytest.raises(ModelError, match="no input refunds_90d"):
        model.score(row)
    with pytest.raises(ModelError, match="not a number"):
        model.score({**next(churn_rows(1)), "sessions_30d": None})


def write(tmp_path, name, data, rules=False):
    top = tmp_path / "models" / ("rules" if rules else "")
    top.mkdir(parents=True, exist_ok=True)
    path = top / (f"{name}.yaml" if rules else f"{name}.json")
    path.write_text(yaml.safe_dump(data) if rules else json.dumps(data))
    return ("rules/" if rules else "") + name


def test_logistic_files_are_checked(tmp_path):
    name = write(tmp_path, "m", {"model": "m", "inputs": ["a", "b"], "intercept": 0, "coefficients": {"a": 1}})
    with pytest.raises(ModelError, match="inputs and coefficients differ"):
        models.load(tmp_path, name)
    name = write(tmp_path, "m", {"model": "m", "inputs": ["a"], "coefficients": {"a": 1}})
    with pytest.raises(ModelError, match="no intercept"):
        models.load(tmp_path, name)
    name = write(tmp_path, "m", {"model": "m", "kind": "forest", "inputs": ["a"]})
    with pytest.raises(ModelError, match="kind 'forest'"):
        models.load(tmp_path, name)


SCORECARD = {
    "model": "card", "kind": "scorecard", "inputs": ["x", "y"],
    "bins": {"x": [{"below": 10, "points": 0}, {"below": 20, "points": 5}, {"points": 9}],
             "y": [{"below": 1, "points": 3}, {"points": 0}]},
    "calibration": {"intercept": -2.0, "per_point": 0.25},
}


def test_scorecard_bins_and_calibration(tmp_path):
    model = models.load(tmp_path, write(tmp_path, "card", SCORECARD))
    assert model.points({"x": 9.99, "y": 0}) == {"x": 0, "y": 3}
    assert model.points({"x": 10, "y": 1}) == {"x": 5, "y": 0}
    assert model.points({"x": 1e9, "y": 7}) == {"x": 9, "y": 0}
    assert model.score({"x": 25, "y": 0}) == 1 / (1 + math.exp(-(-2.0 + 0.25 * 12)))
    assert model.explain({"x": 25, "y": 0})["total"] == 12


@pytest.mark.parametrize("bins, message", [
    ({"x": [{"below": 10, "points": 0}], "y": [{"points": 0}]}, "last bin must have no `below`"),
    ({"x": [{"below": 10, "points": 0}, {"below": 5, "points": 1}, {"points": 2}], "y": [{"points": 0}]},
     "increasing"),
    ({"x": [{"points": 0}]}, "inputs and bins differ"),
])
def test_scorecard_files_are_checked(tmp_path, bins, message):
    name = write(tmp_path, "card", {**SCORECARD, "bins": bins})
    with pytest.raises(ModelError, match=message):
        models.load(tmp_path, name)


def test_the_basket_scorecard():
    model = models.load(REPO, "basket_propensity_v1")
    assert model.kind == "scorecard"
    keen = {"avg_basket_usd": 82.0, "sessions_30d": 30, "days_since_last_order": 2, "refunds_90d": 0}
    gone = {"avg_basket_usd": 41.5, "sessions_30d": 0, "days_since_last_order": 180, "refunds_90d": 4}
    assert 0 < model.score(gone) < model.score(keen) < 1
    assert sum(model.points(keen).values()) == 41 + 31 + 30 + 6


PACK = {
    "pack": "p", "inputs": ["refunds", "basket"], "actions": ["none", "watch", "review"], "default": "none",
    "rules": [
        {"name": "many", "action": "review", "when": [{"input": "refunds", "op": ">=", "value": 5}]},
        {"name": "small", "action": "watch", "when": [{"input": "refunds", "op": ">=", "value": 3},
                                                      {"input": "basket", "op": "<", "value": 20}]},
    ],
}


def test_rule_pack_takes_the_most_severe_action(tmp_path):
    pack = models.load(tmp_path, write(tmp_path, "p", PACK, rules=True))
    assert pack.decide({"refunds": 0, "basket": 5}) == ("none", [])
    assert pack.decide({"refunds": 3, "basket": 5}) == ("watch", ["small"])
    assert pack.decide({"refunds": 6, "basket": 5}) == ("review", ["many", "small"])
    assert pack.decide({"refunds": 6, "basket": 50}) == ("review", ["many"])
    record = pack.record("d_0001", {"refunds": 3, "basket": 5}, "customer_id")
    assert record == {"customer_id": "d_0001", "action": "watch", "rules": ["small"], "pack": "p"}
    explained = pack.explain({"refunds": 3, "basket": 5})
    assert [r["fires"] for r in explained["rules"]] == [False, True]
    assert explained["rules"][1]["when"] == ["refunds >= 3", "basket < 20"]


@pytest.mark.parametrize("change, message", [
    ({"default": "ignore"}, "default 'ignore'"),
    ({"rules": []}, "no rules"),
    ({"rules": [{"name": "a", "action": "ban", "when": [{"input": "refunds", "op": ">", "value": 1}]}]}, "action 'ban'"),
    ({"rules": [{"name": "a", "action": "watch", "when": [{"input": "age", "op": ">", "value": 1}]}]}, "not an input"),
    ({"rules": [{"name": "a", "action": "watch", "when": [{"input": "refunds", "op": "~", "value": 1}]}]}, "unknown op"),
    ({"rules": [{"name": "a", "action": "watch", "when": []}]}, "always fire"),
    ({"rules": [PACK["rules"][0], PACK["rules"][0]]}, "used twice"),
])
def test_rule_pack_files_are_checked(tmp_path, change, message):
    name = write(tmp_path, "p", {**PACK, **change}, rules=True)
    with pytest.raises(ModelError, match=message):
        models.load(tmp_path, name)


def test_rule_packs_live_in_rules(tmp_path):
    write(tmp_path, "p", {**PACK, "kind": "rule_pack"})
    with pytest.raises(ModelError, match="rule packs live in models/rules/"):
        models.load(tmp_path, "p")
    with pytest.raises(ModelError, match="a model is models"):
        models.load(tmp_path, "../p")


def test_every_model_in_the_repository_loads():
    names = models.names(REPO)
    assert {"churn_v3", "churn_v4", "basket_propensity_v1", "rules/refund_watch", "rules/care_flags"} <= set(names)
    for name in names:
        loaded = models.load(REPO, name)
        assert len(loaded.digest) == 64
