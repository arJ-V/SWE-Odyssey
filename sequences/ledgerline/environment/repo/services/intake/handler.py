"""ll-intake: the Lambda behind LedgerAPI.

It validates a request, turns it into a posting request and puts that on ledger.fifo. Nothing is
written to the ledger here; ll-poster does that when it takes the request off the queue.
"""

from __future__ import annotations

import logging

import captures
import validation
from common import http

log = logging.getLogger()
log.setLevel(logging.INFO)

# (HTTP method, API resource) -> function taking (body: dict, raw: str) and returning a response.
ROUTES = {
    ("POST", "/captures"): captures.create,
}


def lambda_handler(event, context):
    route = ROUTES.get((event.get("httpMethod"), event.get("resource")))
    if route is None:
        return http.response(404, {"error": "not_found"})
    try:
        body = http.json_body(event)
    except ValueError as exc:
        return http.response(400, {"error": "invalid_request", "detail": str(exc)})
    try:
        return route(body, http.raw_body(event))
    except validation.Invalid as exc:
        log.info("rejected %s %s: %s %s", event.get("httpMethod"), event.get("resource"), exc.code, exc.detail)
        return http.response(exc.status, {"error": exc.code, "detail": exc.detail})
