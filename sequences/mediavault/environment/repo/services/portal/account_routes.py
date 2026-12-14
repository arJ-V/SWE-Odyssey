"""The tenant's own account: `GET /tenant`, `GET /usage` and `GET /kinds`. Answers: docs/portal-api.md.

`GET /tenant` shows the customer what it bought: its name, plan and quota. The rest of the tenant
record (its contract, its key, its watermark) is account management's, kept in the tenant console
(docs/runbooks/console.md), and is not shown here: a customer reads its contract from the signed
copy, not from our record of it.
"""

from __future__ import annotations

from common import http

import caller
import dates
import params
import registry
import usage

# What a customer sees of its tenant record.
SHOWN = ("tenant_id", "name", "plan", "quota_bytes")


def tenant(event: dict) -> dict:
    owner = caller.tenant(event)
    params.Query.of(event).only()
    view = {name: owner[name] for name in SHOWN if owner.get(name) is not None}
    dates.stamped(view, owner, "created_at")
    return http.respond(200, view)


def usage_page(event: dict) -> dict:
    owner = caller.tenant(event)
    query = params.Query.of(event).only("library")
    return http.respond(200, usage.page(owner, with_library=query.flag("library", True)))


def kinds(event: dict) -> dict:
    caller.tenant(event)
    params.Query.of(event).only()
    return http.respond(200, registry.listing())


ROUTES = {
    ("GET", "/tenant"): tenant,
    ("GET", "/usage"): usage_page,
    ("GET", "/kinds"): kinds,
}
