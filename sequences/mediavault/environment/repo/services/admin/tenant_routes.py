"""Tenants: create, list, show, rename, plan and quota.

    GET  /plans                    the plans and their defaults
    GET  /tenants                  every tenant, one summary each
    POST /tenants                  create a tenant
    GET  /tenants/{id}             one tenant record, in full
    PUT  /tenants/{id}/name        rename
    PUT  /tenants/{id}/plan        change plan (and, when asked, take the new plan's quota)
    PUT  /tenants/{id}/quota       change quota

A quota change writes `quota_bytes` and nothing else. `used_bytes` is the usage figure: the console
shows it and compares a new quota with it, and never writes it (common/audit.py, PROTECTED).
"""

from __future__ import annotations

from common import assets, audit, http, tenants

import console_input
import edits
import operators
import plans

SUMMARY = ("tenant_id", "name", "plan", "quota_bytes", "used_bytes", "created_at")


def summary(record: dict) -> dict:
    view = {name: record.get(name) for name in SUMMARY}
    view["contract_clauses"] = len(tenants.clauses(record))
    view["own_key"] = bool(record.get("kms_alias"))
    view["watermark"] = bool(record.get("watermark"))
    return view


def list_plans(event: dict) -> dict:
    operators.operator(event)
    return http.respond(200, {"plans": plans.catalog()})


def list_tenants(event: dict) -> dict:
    operators.operator(event)
    return http.respond(200, {"tenants": [summary(t) for t in tenants.list_all()]})


def show_tenant(event: dict) -> dict:
    operators.operator(event)
    return http.respond(200, {"tenant": edits.tenant(event)})


def _plan(name) -> dict:
    try:
        return plans.get(name)
    except plans.UnknownPlan as exc:
        raise http.ApiError(400, "unknown_plan", str(exc)) from exc


def create_tenant(event: dict) -> dict:
    operator = operators.operator(event)
    body = http.json_body(event)
    reason = operators.reason(body)
    tenant_id = console_input.tenant_id(body.get("tenant_id"))
    name = console_input.display_name(body.get("name"))
    plan = _plan(body.get("plan"))
    quota = body.get("quota_bytes")
    if quota is None:
        quota = plan["default_quota_bytes"]
        if quota is None:
            raise http.ApiError(400, "quota_required", f"plan {plan['name']} has no default quota; send quota_bytes")
    record = {"tenant_id": tenant_id, "name": name, "plan": plan["name"],
              "quota_bytes": console_input.quota_bytes(quota), "used_bytes": 0, "created_at": assets.now()}
    try:
        entry = audit.create_tenant(record, operator=operator, reason=reason)
    except audit.Exists as exc:
        raise operators.translate(exc) from exc
    return http.respond(201, {"tenant_id": tenant_id, "audit_entry": entry.entry, "tenant": record})


def rename(event: dict) -> dict:
    operator = operators.operator(event)
    record = edits.tenant(event)
    body = http.json_body(event)
    reason = operators.reason(body)
    name = console_input.display_name(body.get("name"))
    before = console_input.expected(body, edits.at(record, ("name",)))
    return edits.apply(record, [audit.Change(("name",), before, name)], operator=operator, reason=reason,
                       action="tenant.rename")


def _check_quota_against_usage(record: dict, quota: int, body: dict) -> None:
    used = record.get("used_bytes") or 0
    if quota < used and body.get("allow_below_usage") is not True:
        raise http.ApiError(409, "quota_below_usage",
                            f"the tenant uses {used} bytes, more than {quota}; uploads would be refused "
                            "until it deletes enough. Send allow_below_usage: true to do it anyway")


def set_plan(event: dict) -> dict:
    operator = operators.operator(event)
    record = edits.tenant(event)
    body = http.json_body(event)
    reason = operators.reason(body)
    plan = _plan(body.get("plan"))
    changes = [audit.Change(("plan",), console_input.expected(body, edits.at(record, ("plan",))), plan["name"])]
    details = {}
    if body.get("apply_plan_quota") is True:
        quota = plan["default_quota_bytes"]
        if quota is None:
            raise http.ApiError(400, "no_plan_quota", f"plan {plan['name']} has no default quota; set the quota "
                                                      "with PUT /tenants/{id}/quota")
        _check_quota_against_usage(record, quota, body)
        changes.append(audit.Change(("quota_bytes",), edits.at(record, ("quota_bytes",)), quota))
        details["quota_from_plan"] = True
    return edits.apply(record, changes, operator=operator, reason=reason, action="tenant.plan", details=details)


def set_quota(event: dict) -> dict:
    operator = operators.operator(event)
    record = edits.tenant(event)
    body = http.json_body(event)
    reason = operators.reason(body)
    quota = console_input.quota_bytes(body.get("quota_bytes"))
    _check_quota_against_usage(record, quota, body)
    before = console_input.expected(body, edits.at(record, ("quota_bytes",)))
    return edits.apply(record, [audit.Change(("quota_bytes",), before, quota)], operator=operator, reason=reason,
                       action="tenant.quota", details={"used_bytes_at_change": record.get("used_bytes")})


ROUTES = {
    ("GET", "/plans"): list_plans,
    ("GET", "/tenants"): list_tenants,
    ("POST", "/tenants"): create_tenant,
    ("GET", "/tenants/{id}"): show_tenant,
    ("PUT", "/tenants/{id}/name"): rename,
    ("PUT", "/tenants/{id}/plan"): set_plan,
    ("PUT", "/tenants/{id}/quota"): set_quota,
}
