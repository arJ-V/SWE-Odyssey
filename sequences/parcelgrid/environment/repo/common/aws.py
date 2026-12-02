"""AWS clients for functions and tools: one per service, pointed at AWS_ENDPOINT_URL when it is set."""

from __future__ import annotations

import os

import boto3
from botocore.config import Config

from common import names

_CONFIG = Config(region_name=names.REGION, retries={"max_attempts": 4, "mode": "standard"},
                 connect_timeout=5, read_timeout=30)
_clients: dict = {}


def client(service: str, *, read_timeout: int | None = None):
    """The client for a service. With `read_timeout` (seconds) the client waits that long for an
    answer and does not send the request again: for calls that run long, like invoking a rebuild."""
    key = (service, read_timeout)
    if key not in _clients:
        config = _CONFIG if read_timeout is None else _CONFIG.merge(
            Config(read_timeout=read_timeout, retries={"max_attempts": 1, "mode": "standard"}))
        _clients[key] = boto3.client(service, endpoint_url=os.environ.get("AWS_ENDPOINT_URL") or None, config=config)
    return _clients[key]


def queue_url(name: str) -> str:
    key = ("queue-url", name)
    if key not in _clients:
        _clients[key] = client("sqs").get_queue_url(QueueName=name)["QueueUrl"]
    return _clients[key]
