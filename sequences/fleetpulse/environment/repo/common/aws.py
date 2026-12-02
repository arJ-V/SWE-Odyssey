"""AWS clients for the functions: one per service, created on first use."""

from __future__ import annotations

import os

import boto3
from botocore.config import Config

REGION = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")
_CONFIG = Config(region_name=REGION, retries={"max_attempts": 3, "mode": "standard"},
                 connect_timeout=5, read_timeout=25)
_clients: dict[tuple[str, str | None], object] = {}


def client(service: str, endpoint_url: str | None = None):
    """A cached client. `endpoint_url` overrides the account endpoint (AWS_ENDPOINT_URL)."""
    key = (service, endpoint_url)
    if key not in _clients:
        _clients[key] = boto3.client(service, endpoint_url=endpoint_url or os.environ.get("AWS_ENDPOINT_URL"),
                                     config=_CONFIG)
    return _clients[key]


def invoker():
    """A Lambda client for tools that invoke a maintenance function and wait for its answer:
    a long read timeout and no automatic retry (a retried invocation would run the job twice)."""
    key = ("lambda", "invoker")
    if key not in _clients:
        _clients[key] = boto3.client("lambda", endpoint_url=os.environ.get("AWS_ENDPOINT_URL"), config=Config(
            region_name=REGION, retries={"max_attempts": 1, "mode": "standard"}, connect_timeout=5, read_timeout=600))
    return _clients[key]
