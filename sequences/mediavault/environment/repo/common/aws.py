"""AWS clients for functions and tools: one per service, configured the same way everywhere.

Every client talks to the endpoint in AWS_ENDPOINT_URL. The S3 client signs with Signature
Version 4 and uses path-style addressing, so the URLs it presigns work from any client.
"""

from __future__ import annotations

import boto3
from botocore.config import Config

from common import config

_clients: dict[str, object] = {}

_BASE = dict(region_name=config.REGION, retries={"max_attempts": 4, "mode": "standard"},
             connect_timeout=5, read_timeout=60)


def client(service: str):
    if service not in _clients:
        options = dict(_BASE)
        if service == "s3":
            options.update(signature_version="s3v4", s3={"addressing_style": "path"})
        _clients[service] = boto3.client(service, endpoint_url=config.ENDPOINT, config=Config(**options))
    return _clients[service]


def s3():
    return client("s3")


def dynamodb():
    return client("dynamodb")


def account_id() -> str:
    return config.ACCOUNT


def function_arn(name: str) -> str:
    return f"arn:aws:lambda:{config.REGION}:{config.ACCOUNT}:function:{name}"


def machine_arn(name: str) -> str:
    return f"arn:aws:states:{config.REGION}:{config.ACCOUNT}:stateMachine:{name}"


def queue_url(name: str) -> str:
    return client("sqs").get_queue_url(QueueName=name)["QueueUrl"]
