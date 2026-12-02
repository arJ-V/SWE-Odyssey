"""Request and response helpers for the Lambda-proxy routes of ControlAPI."""

from __future__ import annotations

import base64
import json


class HttpError(Exception):
    def __init__(self, status: int, message: str, **extra):
        super().__init__(message)
        self.status, self.message, self.extra = status, message, extra


def response(status: int, body: dict) -> dict:
    return {"statusCode": status, "headers": {"Content-Type": "application/json"},
            "body": json.dumps(body, default=_plain)}


def _plain(value):
    # DynamoDB numbers arrive as Decimal.
    return int(value) if value == int(value) else float(value)


def body_of(event: dict) -> dict:
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode()
    try:
        parsed = json.loads(raw)
    except ValueError:
        raise HttpError(400, "the request body is not JSON") from None
    if not isinstance(parsed, dict):
        raise HttpError(400, "the request body must be a JSON object")
    return parsed
