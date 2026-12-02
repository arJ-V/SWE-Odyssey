"""api_key: the tenant's API key, attached to the usage plan of its tier."""

from __future__ import annotations

from common import aws
from tenancy import names, tiers
from tenancy.handlers import entry


def ensure(tenant: dict) -> dict:
    apigw = aws.client("apigateway")
    plan = tiers.usage_plan_id(tenant["tier"])
    key = apigw.create_api_key(name=names.api_key(tenant["tenant_id"]), enabled=True,
                               description=f"tenant {tenant['tenant_id']} ({tenant['tier']})")
    apigw.create_usage_plan_key(usagePlanId=plan, keyId=key["id"], keyType="API_KEY")
    return {"id": key["id"], "usage_plan_id": plan}


def attached(recorded: dict) -> bool:
    """Is the recorded key in its recorded usage plan?"""
    apigw = aws.client("apigateway")
    for page in apigw.get_paginator("get_usage_plan_keys").paginate(usagePlanId=recorded["usage_plan_id"]):
        if any(item["id"] == recorded["id"] for item in page.get("items", [])):
            return True
    return False


def status(tenant: dict) -> dict:
    recorded = entry(tenant, "api_key")
    if not recorded:
        return {"state": "unrecorded", "detail": "no API key recorded"}
    try:
        aws.client("apigateway").get_api_key(apiKey=recorded["id"])
    except Exception as exc:
        if aws.error_code(exc) != "NotFoundException":
            raise
        return {"state": "missing", "detail": f"API key {recorded['id']} is gone"}
    if not attached(recorded):
        return {"state": "missing", "detail": f"API key {recorded['id']} is not in usage plan {recorded['usage_plan_id']}"}
    return {"state": "ok", "detail": f"{recorded['id']} in plan {recorded['usage_plan_id']}"}


def remove(tenant: dict) -> None:
    raise NotImplementedError("offboarding is not built yet")
