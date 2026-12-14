"""mv-admin: the tenant console's API (AdminAPI), used by account management and `mvctl`.

Tenants, plans and quotas (tenant_routes), contracts (contract_routes), tenant keys (key_routes),
watermarks (watermark_routes) and the audit trail (history_routes). Every request names its
operator (`X-Operator`); every change says why and is recorded with its before and after
(common/audit.py, docs/adr/0015-console-audit.md). Routes and their bodies: docs/runbooks/console.md.

The AdminAPI is not a tenant API: it has no `X-Tenant-Id`, and a tenant never calls it.
"""

from __future__ import annotations

import contract_routes
import history_routes
import key_routes
import tenant_routes
import watermark_routes
from common import http

ROUTES: dict[tuple[str, str], object] = {}
for _module in (tenant_routes, contract_routes, key_routes, watermark_routes, history_routes):
    for _route, _action in _module.ROUTES.items():
        if _route in ROUTES:
            raise RuntimeError(f"route {_route} is defined twice")
        ROUTES[_route] = _action


def handler(event, context):
    try:
        action = ROUTES.get(http.route(event))
        if action is None:
            raise http.ApiError(404, "no_route", "no such route")
        return action(event)
    except http.ApiError as exc:
        return http.error(exc)
