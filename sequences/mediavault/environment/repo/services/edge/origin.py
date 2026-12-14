"""The origin: the delivery API's function, `mv-deliver`, asked the way API Gateway asks it.

The edge does not decide anything the delivery API decides (which assets are served, which kinds
exist, where a file is, how long a link lives). On a miss it hands the request to `mv-deliver`
with the same route, path parameters and tenant header the client sent, and takes the answer as
it comes. Whatever the delivery API answers today, the edge answers; what changes in delivery
needs no change here.
"""

from __future__ import annotations

import json
import os
import time

from common import aws

FUNCTION = os.environ.get("EDGE_ORIGIN_FUNCTION", "mv-deliver")
ROUTE = "/assets/{id}/renditions/{kind}"


class OriginError(Exception):
    """The origin could not be asked, or did not answer like an API function."""


def event_for(tenant_id: str, asset_id: str, kind: str, request_id: str | None = None) -> dict:
    """The proxy event API Gateway would send the delivery function for this request."""
    return {
        "resource": ROUTE, "httpMethod": "GET",
        "path": f"/assets/{asset_id}/renditions/{kind}",
        "pathParameters": {"id": asset_id, "kind": kind},
        "headers": {"X-Tenant-Id": tenant_id, "Via": "1.1 mv-edge"},
        "queryStringParameters": None, "body": None, "isBase64Encoded": False,
        "requestContext": {"requestId": request_id or "edge", "stage": "prod", "resourcePath": ROUTE},
    }


def ask(tenant_id: str, asset_id: str, kind: str, request_id: str | None = None) -> tuple[int, dict, dict, int]:
    """(status, answer, headers, milliseconds taken) of the delivery function for this request."""
    started = time.monotonic()
    try:
        response = aws.client("lambda").invoke(
            FunctionName=FUNCTION, Payload=json.dumps(event_for(tenant_id, asset_id, kind, request_id)).encode())
    except Exception as exc:  # noqa: BLE001 - any failure to reach the origin is the same to a client
        raise OriginError(f"{FUNCTION} could not be invoked: {type(exc).__name__}") from exc
    raw = response["Payload"].read() or b"null"
    took = int((time.monotonic() - started) * 1000)
    if response.get("FunctionError"):
        raise OriginError(f"{FUNCTION} failed: {raw[:300]!r}")
    try:
        proxy = json.loads(raw)
        status = int(proxy["statusCode"])
        answer = json.loads(proxy.get("body") or "{}")
    except (ValueError, KeyError, TypeError) as exc:
        raise OriginError(f"{FUNCTION} did not answer like an API function") from exc
    if not isinstance(answer, dict):
        raise OriginError(f"{FUNCTION} answered a body that is not a JSON object")
    return status, answer, dict(proxy.get("headers") or {}), took
