"""The order review rules engine: `featctl run risk_rules --order JSON`.

The order is {"order_id", "customer_id", "amount_minor", ...}. The customer's features come from the
SDK (filled values); the rules are rules.yaml. Prints one JSON object:
{"order_id", "customer_id", "decision": "review" | "approve", "rules": [names of the rules fired]}.
"""

from __future__ import annotations

import argparse
import json
import operator
from pathlib import Path

import yaml

from featurely import config
from featurely.sdk import FeatureClient

OPS = {">": operator.gt, ">=": operator.ge, "<": operator.lt, "<=": operator.le, "==": operator.eq, "!=": operator.ne}


def load_rules() -> list[dict]:
    with open(Path(__file__).with_name("rules.yaml"), encoding="utf-8") as handle:
        return yaml.safe_load(handle)["rules"]


def holds(condition: dict, values: dict, order: dict) -> bool:
    if "ref" in condition:
        actual = values.get(condition["ref"])
    else:
        actual = order.get(condition["order"])
    if actual is None:
        return False
    return OPS[condition["op"]](actual, condition["value"])


def decide(order: dict, rules: list[dict], values: dict) -> dict:
    fired = [rule for rule in rules if all(holds(c, values, order) for c in rule["when"])]
    decision = "review" if any(rule["action"] == "review" for rule in fired) else "approve"
    return {"order_id": order.get("order_id"), "customer_id": order["customer_id"], "decision": decision,
            "rules": [rule["name"] for rule in fired]}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="featctl run risk_rules")
    parser.add_argument("--order", required=True, help='the order, JSON: {"order_id", "customer_id", "amount_minor"}')
    args = parser.parse_args(argv)
    order = json.loads(args.order)
    rules = load_rules()
    refs = sorted({c["ref"] for rule in rules for c in rule["when"] if "ref" in c})
    values = FeatureClient(config.load()).get([order["customer_id"]], refs)[order["customer_id"]]
    print(json.dumps(decide(order, rules, values), sort_keys=True))
    return 0
