"""mv-indexer: the search index (table `search_index`) and the search route that reads it.

The function is called three ways, told apart by the event:

- **Changes to `assets`** (its event source mapping on the table's stream): the assets named in
  the batch are refreshed from their records, a tenant at a time (indexing.py). A batch is
  answered for ReportBatchItemFailures (common/asset_changes.py).
- **`GET /search`** on the PortalAPI (the component adds the route: deploy/components/indexer.py):
  query.py.
- **Operator actions** (`{"action": ...}`, invoked directly): maintenance.py.

See docs/adr/0016-search.md and docs/runbooks/search.md.
"""

from __future__ import annotations

import json
import traceback

import indexing
import maintenance
import query
from common import asset_changes, http, profiles

ROUTES = {("GET", "/search"): query.answer}

# Search answers describe one tenant's library at the moment of the request.
HEADERS = {"Cache-Control": "private, no-store"}


def on_changes(event: dict) -> dict:
    registry = profiles.load_all()

    def act(tenant_id, changes):
        return indexing.refresh_many(tenant_id, asset_changes.asset_ids(changes), registry)["outcomes"]

    answer = asset_changes.handle(event, act)
    print(json.dumps({"indexer": answer["outcomes"], "retry": bool(answer["batchItemFailures"])}))
    return {"batchItemFailures": answer["batchItemFailures"]}


def on_request(event: dict, context) -> dict:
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
    response["headers"] = dict(response.get("headers") or {}, **HEADERS)
    return response


def handler(event, context):
    if asset_changes.is_stream_event(event):
        return on_changes(event)
    if isinstance(event, dict) and "httpMethod" in event:
        return on_request(event, context)
    return maintenance.run(event if isinstance(event, dict) else {})
