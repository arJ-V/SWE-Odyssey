"""mv-shares: share links (docs/runbooks/shares.md).

Two APIs call this function:

- **PortalAPI**, for the asset's owner (routes added by deploy/components/shares.py):
  `POST|GET /assets/{id}/shares`, `DELETE /assets/{id}/shares/{share}` (owner_routes.py).
- **ShareAPI**, for whoever holds a token: `GET /s/{token}`, `GET /s/{token}/{kind}`
  (partner_routes.py).

The store is the `shares` table (common/shares.py); download links come from the delivery API
(origin.py). Every answer carries `X-Request-Id`; a fault of ours is `500 internal` with that id.
"""

from __future__ import annotations

import json
import traceback

import owner_routes
import partner_routes
from common import http

ROUTES = {**owner_routes.ROUTES, **partner_routes.ROUTES}


def handler(event, context):
    request_id = getattr(context, "aws_request_id", None)
    try:
        action = ROUTES.get(http.route(event if isinstance(event, dict) else {}))
        if action is None:
            raise http.ApiError(404, "no_route", "no such route")
        response = action(event, request_id)
    except http.ApiError as exc:
        response = http.error(exc)
    except Exception:  # the trace goes to the function's log, the id to the caller
        traceback.print_exc()
        response = {"statusCode": 500, "headers": {"Content-Type": "application/json"},
                    "body": json.dumps({"error": "internal",
                                        "message": f"something went wrong (request {request_id or 'unknown'})"})}
    response["headers"].setdefault("Cache-Control", "private, no-store")
    if request_id:
        response["headers"]["X-Request-Id"] = request_id
    return response
