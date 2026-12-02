"""Helpers for the operator scripts: reaching ControlAPI and a tenant's API key."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import requests

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from common import aws, config  # noqa: E402

ENDPOINT = os.environ.get("AWS_ENDPOINT_URL", "http://localstack:4566")


def base_url() -> str:
    apis = [a for a in aws.client("apigateway").get_rest_apis(limit=500).get("items", [])
            if a.get("name") == config.API_NAME]
    if not apis:
        raise SystemExit(f"REST API {config.API_NAME} is not deployed")
    return f"{ENDPOINT}/restapis/{apis[0]['id']}/{config.API_STAGE}/_user_request_"


def call(method: str, path: str, body: dict | None = None, api_key: str | None = None) -> tuple[int, dict]:
    response = requests.request(method, base_url() + path, json=body,
                                headers={"x-api-key": api_key} if api_key else {}, timeout=40)
    try:
        return response.status_code, response.json()
    except ValueError:
        return response.status_code, {"message": response.text[:300]}


def api_key_value(tenant: dict) -> str:
    """The value of the tenant's recorded API key."""
    key_id = tenant["resources"]["api_key"]["id"]
    return aws.client("apigateway").get_api_key(apiKey=key_id, includeValue=True)["value"]
