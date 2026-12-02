"""AWS clients for the services and the pipeline: one endpoint, one retry policy."""

from __future__ import annotations

import os

import boto3
from botocore.config import Config

REGION = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")
ENDPOINT = os.environ.get("AWS_ENDPOINT_URL", "http://localstack:4566")

_CONFIG = Config(region_name=REGION, retries={"max_attempts": 4, "mode": "standard"},
                 connect_timeout=10, read_timeout=70)
_clients: dict[str, object] = {}


def client(service: str):
    if service not in _clients:
        _clients[service] = boto3.client(service, endpoint_url=ENDPOINT, config=_CONFIG)
    return _clients[service]


def error_code(exc: Exception) -> str:
    return getattr(exc, "response", {}).get("Error", {}).get("Code", "")


def caller_arn() -> str:
    """Who is running this (recorded with every release)."""
    return client("sts").get_caller_identity()["Arn"]
