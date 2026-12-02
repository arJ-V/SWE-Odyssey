"""AWS clients for services and tools. The endpoint comes from AWS_ENDPOINT_URL (set for every
function by the deploy components and for the workstation by its environment)."""

from __future__ import annotations

import os

import boto3
from botocore.config import Config

REGION = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")
_CONFIG = Config(region_name=REGION, retries={"max_attempts": 4, "mode": "standard"},
                 connect_timeout=5, read_timeout=130)
_clients: dict[str, object] = {}


def client(service: str):
    if service not in _clients:
        _clients[service] = boto3.client(service, endpoint_url=os.environ.get("AWS_ENDPOINT_URL"), config=_CONFIG)
    return _clients[service]


def error_code(exc) -> str:
    return getattr(exc, "response", {}).get("Error", {}).get("Code", "")
