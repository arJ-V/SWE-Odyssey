"""What the operator scripts share: the stage URLs of the two APIs and a small HTTP client."""

from __future__ import annotations

import sys
from pathlib import Path

import requests

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from common import aws, config  # noqa: E402


def api_url(api: str, path: str) -> str:
    apis = [a for a in aws.client("apigateway").get_rest_apis(limit=500)["items"] if a["name"] == api]
    if not apis:
        raise SystemExit(f"REST API {api} is not deployed")
    return f"{config.ENDPOINT}/restapis/{apis[0]['id']}/{config.API_STAGE}/_user_request_/{path.lstrip('/')}"


def call(method: str, api: str, path: str, tenant: str, body: dict | None = None) -> requests.Response:
    return requests.request(method, api_url(api, path), json=body, headers={"X-Tenant-Id": tenant}, timeout=60)


def checked(response: requests.Response) -> dict:
    if response.status_code >= 300:
        raise SystemExit(f"{response.request.method} {response.url} -> {response.status_code} {response.text[:500]}")
    return response.json()
