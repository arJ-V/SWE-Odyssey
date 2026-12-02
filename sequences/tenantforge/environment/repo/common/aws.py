"""AWS clients for functions and tools: one endpoint, one retry policy, cached per process."""

from __future__ import annotations

import os

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

REGION = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")
_CONFIG = Config(region_name=REGION, retries={"max_attempts": 4, "mode": "standard"},
                 connect_timeout=5, read_timeout=70)
_clients: dict[str, object] = {}
_account: list[str] = []


def _session_not_confirmed(response=None, attempts=0, **_):
    """Retry a call the account's gateway refused before it reached the service.

    The gateway in front of the account confirms a function's session with the account before it
    lets a call through. When the account is busy that confirmation can time out, and the call is
    answered 403 "Credential blocked" without having been made. Sending it again is safe.
    """
    if not response or attempts > 6:
        return None
    http, parsed = response
    message = (parsed.get("Error") or {}).get("Message") or parsed.get("message") or ""
    if http.status_code == 403 and "Credential blocked" in f"{message}{getattr(http, 'text', '')}":
        return 0.3 * attempts
    return None


def client(service: str):
    if service not in _clients:
        made = boto3.client(service, endpoint_url=os.environ.get("AWS_ENDPOINT_URL"), config=_CONFIG)
        made.meta.events.register("needs-retry", _session_not_confirmed)
        _clients[service] = made
    return _clients[service]


def account_id() -> str:
    if not _account:
        _account.append(os.environ.get("TF_ACCOUNT_ID") or client("sts").get_caller_identity()["Account"])
    return _account[0]


def error_code(exc: Exception) -> str:
    if isinstance(exc, ClientError):
        return exc.response.get("Error", {}).get("Code", "")
    return ""
