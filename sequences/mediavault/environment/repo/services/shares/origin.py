"""Download links come from the delivery API's function, `mv-deliver`, asked as API Gateway asks it.

A share decides who may have a link (the token, its lifetime, its kinds, whether the asset is
shown). It does not decide what the link points at, which kinds exist, whether the asset can be
delivered yet or how long a link lives: the delivery API does, for the asset's owner and for a
partner alike, and the share passes its answer on. A change to delivery needs no change here.
"""

from __future__ import annotations

import json
import os

from common import aws

FUNCTION = os.environ.get("SHARES_ORIGIN_FUNCTION", "mv-deliver")
ROUTE = "/assets/{id}/renditions/{kind}"


class OriginError(Exception):
    """The delivery function could not be asked, or did not answer like an API function."""


def ask(tenant_id: str, asset_id: str, kind: str, request_id: str | None = None) -> tuple[int, dict]:
    """(status, answer) of the delivery function for the owner's request for this file."""
    event = {
        "resource": ROUTE, "httpMethod": "GET", "path": f"/assets/{asset_id}/renditions/{kind}",
        "pathParameters": {"id": asset_id, "kind": kind},
        "headers": {"X-Tenant-Id": tenant_id, "Via": "1.1 mv-shares"},
        "queryStringParameters": None, "body": None, "isBase64Encoded": False,
        "requestContext": {"requestId": request_id or "shares", "stage": "prod", "resourcePath": ROUTE},
    }
    try:
        response = aws.client("lambda").invoke(FunctionName=FUNCTION, Payload=json.dumps(event).encode())
    except Exception as exc:  # noqa: BLE001 - any failure to reach delivery is the same to a partner
        raise OriginError(f"{FUNCTION} could not be invoked: {type(exc).__name__}") from exc
    raw = response["Payload"].read() or b"null"
    if response.get("FunctionError"):
        raise OriginError(f"{FUNCTION} failed: {raw[:300]!r}")
    try:
        proxy = json.loads(raw)
        status, answer = int(proxy["statusCode"]), json.loads(proxy.get("body") or "{}")
    except (ValueError, KeyError, TypeError) as exc:
        raise OriginError(f"{FUNCTION} did not answer like an API function") from exc
    if not isinstance(answer, dict):
        raise OriginError(f"{FUNCTION} answered a body that is not a JSON object")
    return status, answer
