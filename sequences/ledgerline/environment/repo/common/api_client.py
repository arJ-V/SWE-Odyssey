"""Calling LedgerAPI from tools and from ledgerctl (standard library only)."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from common import aws, settings


_bases: dict[str, str] = {}


def base_url(api: str = settings.API_NAME) -> str:
    if api not in _bases:
        apis = [item for item in aws.client("apigateway").get_rest_apis(limit=500).get("items", [])
                if item.get("name") == api]
        if not apis:
            raise RuntimeError(f"REST API {api} is not deployed")
        endpoint = os.environ.get("AWS_ENDPOINT_URL", "http://localstack:4566").rstrip("/")
        _bases[api] = f"{endpoint}/restapis/{apis[0]['id']}/{settings.API_STAGE}/_user_request_"
    return _bases[api]


def post(path: str, body: dict, timeout: float = 30, *, api: str = settings.API_NAME, method: str = "POST",
         headers: dict | None = None) -> tuple[int, dict]:
    """Send JSON to the prod stage. Returns (status, parsed body); HTTP errors are returned, not raised."""
    return call(method, path, body, timeout=timeout, api=api, headers=headers)


def call(method: str, path: str, body: dict | None = None, *, timeout: float = 30, api: str = settings.API_NAME,
         headers: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(f"{base_url(api)}/{path.lstrip('/')}", data=data,
                                     headers=dict({"Content-Type": "application/json"}, **(headers or {})), method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            status, text = answer.status, answer.read().decode()
    except urllib.error.HTTPError as exc:
        status, text = exc.code, exc.read().decode()
    try:
        return status, json.loads(text or "{}")
    except ValueError:
        return status, {"raw": text}
