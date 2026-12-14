"""mv-analyze: media analysis (docs/runbooks/analysis.md).

Two kinds of caller:

- **PortalAPI**, for the asset's owner (routes added by deploy/components/analyze.py):
  `POST /assets/{id}/analysis`, `GET /assets/{id}/analysis` (routes.py).
- **Operators**, invoking the function directly with `{"action": ...}` (actions.py).

The analysis itself is analysis.py; results are kept in the `analysis` table
(common/analysis_store.py). Every API answer carries `X-Request-Id`; a fault of ours is
`500 internal` with that id.
"""

from __future__ import annotations

import json
import traceback

import actions
import routes
from common import http


def _api(event: dict, request_id: str | None) -> dict:
    try:
        action = routes.ROUTES.get(http.route(event))
        if action is None:
            raise http.ApiError(404, "no_route", "no such route")
        response = action(event)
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


def handler(event, context):
    request_id = getattr(context, "aws_request_id", None)
    if isinstance(event, dict) and "action" in event and "httpMethod" not in event:
        return actions.run(event)
    return _api(event if isinstance(event, dict) else {}, request_id)
