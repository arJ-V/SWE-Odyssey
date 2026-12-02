"""Request and response helpers for the functions behind the REST APIs (Lambda proxy events)."""

from __future__ import annotations

import base64
import json

TENANT_HEADER = "x-tenant-id"


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str = ""):
        super().__init__(message or code)
        self.status, self.code, self.message = status, code, message or code


def respond(status: int, body: dict) -> dict:
    return {"statusCode": status, "headers": {"Content-Type": "application/json"},
            "body": json.dumps(body, separators=(",", ":"))}


def error(exc: ApiError) -> dict:
    return respond(exc.status, {"error": exc.code, "message": exc.message})


def header(event: dict, name: str) -> str | None:
    for key, value in (event.get("headers") or {}).items():
        if key.lower() == name.lower():
            return value
    return None


def tenant_id(event: dict) -> str:
    value = (header(event, TENANT_HEADER) or "").strip()
    if not value:
        raise ApiError(401, "tenant_required", "send the X-Tenant-Id header")
    return value


def path_parameter(event: dict, name: str) -> str:
    value = (event.get("pathParameters") or {}).get(name)
    if not value:
        raise ApiError(400, "bad_request", f"missing path parameter {name}")
    return value


def json_body(event: dict) -> dict:
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode()
    try:
        body = json.loads(raw)
    except ValueError as exc:
        raise ApiError(400, "bad_request", "the body is not JSON") from exc
    if not isinstance(body, dict):
        raise ApiError(400, "bad_request", "the body must be a JSON object")
    return body


def route(event: dict) -> tuple[str, str]:
    """(METHOD, resource template), e.g. ("POST", "/assets/{id}/multipart")."""
    return (event.get("httpMethod") or "").upper(), event.get("resource") or event.get("path") or ""
