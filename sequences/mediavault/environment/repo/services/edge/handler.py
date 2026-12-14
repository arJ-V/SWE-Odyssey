"""mv-edge: the edge cache in front of the delivery API (EdgeAPI).

    GET /assets/{id}/renditions/{kind}   as the DeliveryAPI's route, served from the edge's store
                                         when it can be (serve.py), with `X-Cache: Hit|Miss|Pass`

The function is called three ways, told apart by the event:

- **Requests** from the EdgeAPI: serve.py.
- **Changes to `assets`** (its event source mapping on the table's stream): every asset named in
  the batch is purged (purge.py).
- **Operator actions** (`{"action": ...}`, invoked directly): maintenance.py.

See docs/adr/0017-edge-cache.md and docs/runbooks/edge-cache.md.
"""

from __future__ import annotations

import json
import traceback

import maintenance
import purge
import serve
from common import asset_changes, http

ROUTES = {("GET", "/assets/{id}/renditions/{kind}"): serve.answer}


def on_request(event: dict, context) -> dict:
    request_id = getattr(context, "aws_request_id", None)
    try:
        action = ROUTES.get(http.route(event))
        if action is None:
            raise http.ApiError(404, "no_route", "no such route")
        response = action(event, request_id)
    except http.ApiError as exc:
        response = http.error(exc)
        response["headers"]["Cache-Control"] = "private, no-store"
    except Exception:  # an answer the client can quote, and the trace in the function's log
        traceback.print_exc()
        response = {"statusCode": 500, "headers": {"Content-Type": "application/json", "Cache-Control": "private, no-store"},
                    "body": json.dumps({"error": "internal",
                                        "message": f"something went wrong (request {request_id or 'unknown'})"})}
    if request_id:
        response["headers"]["X-Request-Id"] = request_id
    return response


def handler(event, context):
    if asset_changes.is_stream_event(event):
        return purge.on_changes(event)
    if isinstance(event, dict) and "httpMethod" in event:
        return on_request(event, context)
    return maintenance.run(event if isinstance(event, dict) else {})
