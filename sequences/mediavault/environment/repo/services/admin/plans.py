"""The plans a tenant can be on, and what each sets by default.

A plan is a default, not a promise: a tenant's quota starts at its plan's quota when the tenant is
created and is changed on its own afterwards (`PUT /tenants/{id}/quota`). Changing a tenant's
plan leaves its quota alone unless the request asks for the new plan's quota. What a customer
negotiated beyond its plan is in its contract (docs/adr/0009-tenant-contracts.md), never here.

`enterprise` has no default quota: an enterprise tenant is created with the quota sales agreed.
"""

from __future__ import annotations

MIB = 1024 * 1024
GIB = 1024 * MIB

PLANS: dict[str, dict] = {
    "team": {"title": "Team", "default_quota_bytes": 512 * MIB,
             "summary": "small teams; the plan development tenants are created on"},
    "studio": {"title": "Studio", "default_quota_bytes": 8 * GIB,
               "summary": "production studios; priority support"},
    "enterprise": {"title": "Enterprise", "default_quota_bytes": None,
                   "summary": "negotiated quota and terms; a contract is expected"},
}


class UnknownPlan(ValueError):
    pass


def get(name: str) -> dict:
    if name not in PLANS:
        raise UnknownPlan(f"no plan {name!r}; plans: {', '.join(PLANS)}")
    return dict(PLANS[name], name=name)


def default_quota(name: str) -> int | None:
    return get(name)["default_quota_bytes"]


def catalog() -> list[dict]:
    return [dict(plan, name=name) for name, plan in PLANS.items()]
