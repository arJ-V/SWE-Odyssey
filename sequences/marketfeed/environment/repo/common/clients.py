"""The client factory: the one place where AWS clients are built.

Everything that talks to AWS, in a function or in a tool, gets its client here. That is what
lets one configuration (endpoint, timeouts, retry budget) and the fault drill hooks apply to the
whole system; `feedctl verify` rejects a client built anywhere else (docs/adr/0002-shared-layer.md).
"""

from __future__ import annotations

import functools
import os

import boto3
from botocore.config import Config

from common import config, faults, parity

# The retry budget is pinned here rather than left to the library's defaults, which differ by
# service and by library version. `max_attempts` is the number of retries after the first try.
RETRIES = {"mode": "legacy", "max_attempts": 1}

_CONFIG = Config(region_name=config.REGION, retries=RETRIES, connect_timeout=5, read_timeout=60)


GUARD_ATTEMPTS = 8


def _endpoint() -> str | None:
    return os.environ.get("AWS_ENDPOINT_URL")


def _retry_guard_refusal(response=None, attempts=0, **_):
    """The account's credential guard checks every function session against the backend and, when
    the backend is too busy to answer in time, refuses the request with a 403 ("Credential blocked
    by the LocalStack guard"). Nothing was executed, and the SDK does not retry a 403, so this
    asks for another attempt after a short pause. Any other answer is left to the retry budget."""
    if response is None or attempts >= GUARD_ATTEMPTS:
        return None
    http = response[0]
    if getattr(http, "status_code", None) == 403 and b"Credential blocked" in (getattr(http, "content", b"") or b""):
        return 0.5 * attempts
    return None


def _prepare(made, service: str):
    made.meta.events.register("needs-retry", _retry_guard_refusal, unique_id="mf-guard-refusal")
    if service == "dynamodb":
        faults.attach(made)
    if service == "sqs":
        parity.attach(made)
    return made


@functools.lru_cache(maxsize=None)
def client(service: str):
    """A low-level client for `service`."""
    return _prepare(boto3.client(service, endpoint_url=_endpoint(), config=_CONFIG), service)


@functools.lru_cache(maxsize=None)
def resource():
    """The DynamoDB resource (Table objects, Python types in and out)."""
    made = boto3.resource("dynamodb", endpoint_url=_endpoint(), config=_CONFIG)
    _prepare(made.meta.client, "dynamodb")
    return made


def table(name: str):
    return resource().Table(name)
