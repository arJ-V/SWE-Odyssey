"""AWS clients for services and tools: one cached client per service, at the configured endpoint."""

import os

import boto3
from botocore.config import Config

from common import config

_CONFIG = Config(region_name=config.REGION, retries={"max_attempts": 4, "mode": "standard"},
                 connect_timeout=5, read_timeout=60)
_clients = {}


def client(service):
    if service not in _clients:
        _clients[service] = boto3.client(service, endpoint_url=os.environ.get("AWS_ENDPOINT_URL"), config=_CONFIG)
    return _clients[service]


def account_id():
    return os.environ.get("AWS_ACCOUNT_ID", "000000000000")


def topic_arn(name):
    return f"arn:aws:sns:{config.REGION}:{account_id()}:{name}"
