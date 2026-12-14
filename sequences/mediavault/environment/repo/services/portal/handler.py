"""mv-portal: the customer portal's API (PortalAPI). It reads; it never writes.

    GET /assets                          browse the library: filter, sort, page, facets
    GET /activity                        what changed lately
    GET /assets/{id}                     one asset in full: files, timeline, metadata
    GET /assets/{id}/status              where an upload is
    GET /assets/{id}/renditions          the asset's files
    GET /assets/{id}/renditions/{kind}   one of them
    POST /assets/lookup                  summaries of several assets by id
    GET /tenant                          the tenant's name, plan and quota
    GET /usage                           storage used against the quota; the library in counts
    GET /kinds                           the rendition kinds in service, and the retired ones

Every request names its tenant in `X-Tenant-Id` and sees only that tenant's assets, and of those
only the ones the portal shows (visibility.py). What an asset's files are is decided in one place
(files.py) from the record and the kinds in profiles/ (registry.py). Other components may add routes
of their own functions to the API (deploy/components/portal_api.py); this function does not answer
them. Routes, parameters and answers: docs/portal-api.md.
"""

from __future__ import annotations

import json
import traceback

import account_routes
import asset_routes
import browse_routes
import lookup_routes
import registry
import rendition_routes
from common import http

ROUTES: dict[tuple[str, str], object] = {}
for _module in (browse_routes, asset_routes, rendition_routes, lookup_routes, account_routes):
    for _route, _action in _module.ROUTES.items():
        if _route in ROUTES:
            raise RuntimeError(f"route {_route} is defined twice")
        ROUTES[_route] = _action

# Answers describe the caller's own library at the moment of the request: no shared cache may keep them.
HEADERS = {"Cache-Control": "private, no-store"}


def _with_headers(response: dict, context) -> dict:
    response["headers"] = dict(response.get("headers") or {}, **HEADERS)
    request_id = getattr(context, "aws_request_id", None)
    if request_id:
        response["headers"]["X-Request-Id"] = request_id
    return response


def handler(event, context):
    registry.reset()
    try:
        action = ROUTES.get(http.route(event))
        if action is None:
            raise http.ApiError(404, "no_route", "no such route")
        response = action(event)
    except http.ApiError as exc:
        response = http.error(exc)
    except Exception:  # an answer the client can quote, and the trace in the function's log
        traceback.print_exc()
        request_id = getattr(context, "aws_request_id", None) or "unknown"
        response = {"statusCode": 500, "headers": {"Content-Type": "application/json"},
                    "body": json.dumps({"error": "internal", "message": f"something went wrong (request {request_id})"})}
    return _with_headers(response, context)
