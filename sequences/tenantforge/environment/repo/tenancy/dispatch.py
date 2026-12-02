"""Runs one handler operation for one tenant: the single door every lifecycle step goes through.

ensure: the handler brings the kind into existence and returns what it made; that is recorded
under the tenant's `resources.<kind>`. remove: the handler takes the kind away and the record
entry is dropped. status: the handler reports whether the record matches the account.
"""

from __future__ import annotations

import importlib
import re

from tenancy import faults, registry

OPS = ("ensure", "status", "remove")
_KIND = re.compile(r"^[a-z][a-z0-9_]*$")


def handler_for(kind: str):
    if not _KIND.match(kind or ""):
        raise ValueError(f"not a resource kind: {kind!r}")
    return importlib.import_module(f"tenancy.handlers.{kind}")


def run(op: str, kind: str, tenant_id: str) -> dict:
    handler = handler_for(kind)
    tenant = registry.require(tenant_id)
    if op == "status":
        return handler.status(tenant)
    faults.hit(tenant_id, op, kind, "before")
    if op == "ensure":
        entry = handler.ensure(tenant)
        faults.hit(tenant_id, op, kind, "after")
        registry.record_resource(tenant_id, kind, entry)
        return {"kind": kind, "recorded": sorted(entry)}
    if op == "remove":
        handler.remove(tenant)
        faults.hit(tenant_id, op, kind, "after")
        registry.drop_resource(tenant_id, kind)
        return {"kind": kind, "removed": True}
    raise ValueError(f"unknown operation {op!r}")
