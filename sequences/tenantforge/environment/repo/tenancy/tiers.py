"""Tiers: the usage plan a tenant's API key belongs to and the defaults of its settings."""

from __future__ import annotations

import json
from pathlib import Path

from common import aws

DEFAULTS = Path(__file__).resolve().parent / "defaults"


def tiers() -> dict:
    return json.loads((DEFAULTS / "tiers.json").read_text())


def parameter_defaults(tenant: dict) -> dict[str, str]:
    """Relative parameter name -> initial value for this tenant."""
    values = dict(json.loads((DEFAULTS / "parameters.json").read_text()))
    values.update(tiers()[tenant["tier"]].get("parameters", {}))
    values["billing/tier"] = tenant["tier"]
    values["meta/display_name"] = tenant["name"]
    return values


def usage_plan_id(tier: str) -> str:
    wanted = tiers()[tier]["usage_plan"]
    for page in aws.client("apigateway").get_paginator("get_usage_plans").paginate():
        for plan in page.get("items", []):
            if plan.get("name") == wanted:
                return plan["id"]
    raise LookupError(f"no usage plan named {wanted}")
