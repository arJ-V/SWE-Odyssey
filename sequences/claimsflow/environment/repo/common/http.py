"""Answers of the API functions (Lambda proxy integration)."""

from __future__ import annotations

import json

from common import db


def answer(status: int, body: dict) -> dict:
    return {"statusCode": status, "headers": {"Content-Type": "application/json"},
            "body": json.dumps(db.plain(body))}


def error(status: int, code: str, message: str, **extra) -> dict:
    return answer(status, dict(extra, error=code, message=message))


def body_of(event: dict) -> dict | None:
    """The request body as a JSON object, or None when it is not one."""
    try:
        body = json.loads(event.get("body") or "")
    except ValueError:
        return None
    return body if isinstance(body, dict) else None
