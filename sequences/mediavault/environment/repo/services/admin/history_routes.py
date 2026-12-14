"""The audit trail, read back.

    GET /tenants/{id}/history[?attribute=contract&limit=50&before=<entry>]   a tenant's changes, newest first
    GET /audit?operator=<name>[&limit=50]                                    what one operator did

`attribute` keeps the entries that changed that attribute or something inside it (`contract`,
`contract.clauses.<name>`, `quota_bytes`, `watermark`, ...). An entry shows each change's before
and after exactly as they were; a side that was absent is shown as absent.
"""

from __future__ import annotations

from common import audit, http

import console_input
import edits
import operators

SCAN_CEILING = 2000


def _touches(entry: audit.Entry, attribute: tuple[str, ...]) -> bool:
    for change in entry.changes:
        path = tuple(change["path"])
        shorter = min(len(path), len(attribute))
        if path[:shorter] == attribute[:shorter]:
            return True
    return False


def _view(entry: audit.Entry) -> dict:
    view = entry.view()
    view["changes"] = [{"path": ".".join(c["path"]), "before": _side(c["before"]), "after": _side(c["after"])}
                       for c in entry.changes]
    return view


def _side(side: dict) -> dict:
    value = audit.recorded_value(side)
    return {"absent": True} if value is audit.ABSENT else {"value": value}


def tenant_history(event: dict) -> dict:
    operators.operator(event)
    record = edits.tenant(event)
    limit = console_input.limit(event)
    attribute = console_input.query(event, "attribute")
    before = console_input.query(event, "before")
    subject = audit.tenant_subject(record["tenant_id"])
    if not attribute:
        entries = audit.history(subject, limit=limit, before=before)
        return http.respond(200, {"tenant_id": record["tenant_id"], "entries": [_view(e) for e in entries],
                                  "next": entries[-1].entry if len(entries) == limit else None})
    wanted = tuple(attribute.split("."))
    found, scanned, cursor = [], 0, before
    while len(found) < limit and scanned < SCAN_CEILING:
        page = audit.history(subject, limit=100, before=cursor)
        if not page:
            cursor = None
            break
        scanned += len(page)
        cursor = page[-1].entry
        found += [e for e in page if _touches(e, wanted)]
        if len(page) < 100:
            cursor = None
            break
    return http.respond(200, {"tenant_id": record["tenant_id"], "attribute": attribute,
                              "entries": [_view(e) for e in found[:limit]],
                              "next": found[limit - 1].entry if len(found) > limit else cursor})


def by_operator(event: dict) -> dict:
    operators.operator(event)
    who = console_input.query(event, "operator")
    if not who:
        raise http.ApiError(400, "operator_required", "name the operator: /audit?operator=<name>")
    entries = audit.by_operator(who, limit=console_input.limit(event))
    return http.respond(200, {"operator": who, "entries": [dict(_view(e), subject=e.subject) for e in entries]})


ROUTES = {
    ("GET", "/tenants/{id}/history"): tenant_history,
    ("GET", "/audit"): by_operator,
}
