"""Resource names and AWS clients.

Names are fixed: the deploy components create exactly these resources, and every function and
tool finds them here.
"""

from __future__ import annotations

import os

import boto3
from botocore.config import Config

STREAM = "audit-stream"
LAKE_BUCKET = "al-lake"
LEGACY_BUCKET = "al-legacy-raw"
INDEX_TABLE = "lake_index"
VAULT_TABLE = "token_vault"
VAULT_BACKUP_TABLE = "token_vault_backup"
LAKE_KEY_ALIAS = "alias/al-lake"
VAULT_KEY_ALIAS = "alias/al-vault"
AUDIT_LOG_GROUP_PREFIX = "/auditlake/"
AUDIT_LOG_STREAM = "audit"

# Tenant under which events of types that are not tenant-scoped are stored.
PLATFORM_TENANT = "_platform"

_CONFIG = Config(region_name=os.environ.get("AWS_DEFAULT_REGION", "us-east-1"),
                 retries={"max_attempts": 5, "mode": "standard"}, connect_timeout=10, read_timeout=60)
_clients: dict[str, object] = {}


def client(service: str):
    if service not in _clients:
        _clients[service] = boto3.client(service, endpoint_url=os.environ.get("AWS_ENDPOINT_URL"), config=_CONFIG)
    return _clients[service]


def service_name() -> str:
    """The name of the running function (or of the tool, on a workstation)."""
    return os.environ.get("AWS_LAMBDA_FUNCTION_NAME") or os.environ.get("AUDITLAKE_SOURCE", "operator")
