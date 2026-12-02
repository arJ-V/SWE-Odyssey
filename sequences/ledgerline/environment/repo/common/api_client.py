"""Calling LedgerAPI from tools and from ledgerctl (standard library only)."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from common import aws, settings


def base_url() -> str:
    apis = [api for api in aws.client("apigateway").get_rest_apis(limit=500).get("items", [])
            if api.get("name") == settings.API_NAME]
    if not apis:
        raise RuntimeError(f"REST API {settings.API_NAME} is not deployed")
    endpoint = os.environ.get("AWS_ENDPOINT_URL", "http://localstack:4566").rstrip("/")
    return f"{endpoint}/restapis/{apis[0]['id']}/{settings.API_STAGE}/_user_request_"


def post(path: str, body: dict, timeout: float = 30) -> tuple[int, dict]:
    """POST JSON to the prod stage. Returns (status, parsed body); HTTP errors are returned, not raised."""
    request = urllib.request.Request(f"{base_url()}/{path.lstrip('/')}", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            status, text = answer.status, answer.read().decode()
    except urllib.error.HTTPError as exc:
        status, text = exc.code, exc.read().decode()
    try:
        return status, json.loads(text or "{}")
    except ValueError:
        return status, {"raw": text}
