"""mv-webhooks: tenant webhooks (docs/adr/0019-webhooks.md, docs/runbooks/webhooks.md).

One function, four kinds of call:

- **The `assets` stream** (a KEYS_ONLY DynamoDB stream): changes to assets become events
  (announce.py).
- **The `webhook-deliveries` queue**: each message is one event for one endpoint, posted and signed
  (deliver.py).
- **PortalAPI**, for the tenant (routes added by deploy/components/webhooks.py): endpoints, their
  secrets, tests, events and delivery attempts (routes.py).
- **Operators**, invoked directly with `{"action": ...}` (actions.py).

The store is the `webhooks` table (common/webhook_store.py). Every API answer carries
`X-Request-Id`; a fault of ours is `500 internal` with that id.
"""

from __future__ import annotations

import json
import traceback

import actions
import announce
import deliver
import routes
from common import asset_changes, http

SQS_SOURCE = "aws:sqs"


def is_queue_event(event: dict) -> bool:
    records = event.get("Records") if isinstance(event, dict) else None
    return bool(records) and all(isinstance(r, dict) and r.get("eventSource") == SQS_SOURCE for r in records)


def api(event: dict, request_id: str | None) -> dict:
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
    event = event if isinstance(event, dict) else {}
    if asset_changes.is_stream_event(event):
        return announce.handle(event)
    if is_queue_event(event):
        return deliver.handle(event)
    if "httpMethod" in event:
        return api(event, getattr(context, "aws_request_id", None))
    if "action" in event:
        return actions.run(event)
    return {"ok": False, "error": "not a stream batch, a queue batch, an API request or an operator action"}
