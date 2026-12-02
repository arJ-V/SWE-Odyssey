"""Names of the resources the functions use, and the AWS clients to reach them.

The account sits behind a credential gateway that checks a function's session before it lets a
request through. When it cannot check in time it answers 403 without an AWS error code, and the
request has not reached AWS. client() returns clients that simply make such a call again.
"""

from __future__ import annotations

import os
import time
from functools import lru_cache
from pathlib import Path

from botocore.exceptions import ClientError

REGION = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")
ACCOUNT = "000000000000"

# DynamoDB
CLAIMS_TABLE = "claims"
POLICIES_TABLE = "policies"
REVIEW_TASKS_TABLE = "review_tasks"
PAYOUTS_TABLE = "payouts"
AUDIT_TABLE = "claim_audit"
BANK_TRANSFERS_TABLE = "bank_transfers"
SIM_BANK_ACCOUNTS_TABLE = "sim_bank_accounts"
SIM_FRAUD_SIGNALS_TABLE = "sim_fraud_signals"

# Queues, topics, buses, buckets
REVIEW_QUEUE = "review-tasks"
PAYOUTS_QUEUE = "payouts.fifo"
PAYOUTS_DLQ = "payouts-dlq"
AUDIT_QUEUE = "cf-audit"
BUS = "cf-bus"
EVENT_SOURCE = "claimsflow"
NOTIFY_TOPIC = "cf-notifications"
DOCUMENTS_BUCKET = "cf-documents"

MACHINE = "ClaimMachine"
MACHINE_ARN = f"arn:aws:states:{REGION}:{ACCOUNT}:stateMachine:{MACHINE}"
API_NAME = "ClaimsAPI"
API_STAGE = "prod"

# Where the packaged model/ and rules/ directories are: beside common/ in a Lambda, the
# repository root on a workstation.
ROOT = Path(__file__).resolve().parents[1]



class _Patient:
    """A client whose calls are made again when the gateway turned them away unchecked."""

    ATTEMPTS = 5

    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, name: str):
        attribute = getattr(self._inner, name)
        if not callable(attribute) or name.startswith(("generate_", "get_paginator", "get_waiter", "can_paginate")):
            return attribute

        def call(*args, **kwargs):
            for attempt in range(1, self.ATTEMPTS + 1):
                try:
                    return attribute(*args, **kwargs)
                except ClientError as exc:
                    if exc.response.get("Error", {}).get("Code") != "403" or attempt == self.ATTEMPTS:
                        raise
                    time.sleep(0.5 * attempt)
        return call


@lru_cache(maxsize=None)
def client(service: str):
    # boto3 is imported here, on first use, and not when the module is loaded: a function that has
    # to load it before it can report ready takes noticeably longer to start.
    import boto3
    from botocore.config import Config
    settings = Config(region_name=REGION, retries={"max_attempts": 4, "mode": "standard"}, connect_timeout=5, read_timeout=70)
    return _Patient(boto3.client(service, endpoint_url=os.environ.get("AWS_ENDPOINT_URL"), config=settings))


def queue_url(name: str) -> str:
    return client("sqs").get_queue_url(QueueName=name)["QueueUrl"]


def function_name() -> str:
    """Who is running: the Lambda function's name, or `operator` on a workstation."""
    return os.environ.get("AWS_LAMBDA_FUNCTION_NAME", "operator")
