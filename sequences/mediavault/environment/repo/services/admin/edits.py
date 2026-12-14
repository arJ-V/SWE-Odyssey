"""Reading a tenant for a change, and making the change through the audit trail."""

from __future__ import annotations

from common import audit, http, tenants

import operators


def tenant(event: dict) -> dict:
    """The tenant named by the path, as stored now; 404 when there is none."""
    found = tenants.get(http.path_parameter(event, "id"))
    if found is None:
        raise http.ApiError(404, "unknown_tenant", "no such tenant")
    return found


def at(record: dict, path: tuple[str, ...]):
    """The value at `path` in a record, or audit.ABSENT."""
    value = record
    for part in path:
        if not isinstance(value, dict) or part not in value:
            return audit.ABSENT
        value = value[part]
    return value


def apply(record: dict, changes: list[audit.Change], *, operator: str, reason: str, action: str,
          details: dict | None = None, status: int = 200) -> dict:
    """Make the changes that change something, with their audit entry, and answer with the record
    as it is afterwards. A request that changes nothing writes nothing and says so."""
    effective = [c for c in changes if not same(c.before, c.after)]
    tenant_id = record["tenant_id"]
    if not effective:
        return http.respond(200, {"tenant_id": tenant_id, "unchanged": True, "tenant": record})
    try:
        entry = audit.change_tenant(tenant_id, effective, operator=operator, action=action, reason=reason,
                                    details=details)
    except (audit.Missing, audit.Stale) as exc:
        raise operators.translate(exc) from exc
    return http.respond(status, {"tenant_id": tenant_id, "changed": [".".join(c.path) for c in effective],
                                 "audit_entry": entry.entry, "tenant": tenants.get(tenant_id)})


def same(a, b) -> bool:
    if a is audit.ABSENT or b is audit.ABSENT:
        return a is b
    return a == b
