"""Small helpers for the API Gateway proxy handlers."""

from __future__ import annotations

import base64
import json


def response(status: int, body: dict) -> dict:
    return {"statusCode": status, "headers": {"Content-Type": "application/json"},
            "body": json.dumps(body, separators=(",", ":"), sort_keys=True)}


def raw_body(event: dict) -> str:
    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode("utf-8")
    return body


def json_body(event: dict) -> dict:
    """The request body as a JSON object; ValueError when it is anything else."""
    parsed = json.loads(raw_body(event) or "null")
    if not isinstance(parsed, dict):
        raise ValueError("the request body must be a JSON object")
    return parsed
