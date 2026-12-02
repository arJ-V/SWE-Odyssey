"""Shared helpers for the platform fact probes (run inside the dev stack's workstation as the builder).

    devstack.py sh sequences/ledgerline -- python3 /seq/testing/fact_probes/P1.py

Every probe creates its own resources under a `probe-` prefix and exits 0 when the fact holds.
"""

import io
import json
import os
import sys
import time
import uuid
import zipfile

import boto3
from botocore.config import Config

ENDPOINT = os.environ.get("AWS_ENDPOINT_URL", "http://localstack:4566")
CONFIG = Config(region_name="us-east-1", retries={"max_attempts": 3, "mode": "standard"}, read_timeout=120)
TRUST = {"Version": "2012-10-17", "Statement": [
    {"Effect": "Allow", "Principal": {"Service": ["lambda.amazonaws.com", "states.amazonaws.com"]},
     "Action": "sts:AssumeRole"}]}


def client(service):
    return boto3.client(service, endpoint_url=ENDPOINT, config=CONFIG)


def tag():
    return uuid.uuid4().hex[:8]


def role(name):
    iam = client("iam")
    try:
        return iam.create_role(RoleName=name, AssumeRolePolicyDocument=json.dumps(TRUST))["Role"]["Arn"]
    except iam.exceptions.EntityAlreadyExistsException:
        return iam.get_role(RoleName=name)["Role"]["Arn"]


def function(name, source, env=None, timeout=15):
    """Create a python3.11 Lambda from inline source (handler: handler.handler) and wait until Active."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("handler.py", source)
    lam = client("lambda")
    variables = {"AWS_ENDPOINT_URL": "http://localstack:4566"}
    variables.update(env or {})
    arn = lam.create_function(FunctionName=name, Runtime="python3.11", Handler="handler.handler",
                              Role=role(f"{name}-role"), Code={"ZipFile": buffer.getvalue()}, Timeout=timeout,
                              Environment={"Variables": variables})["FunctionArn"]
    deadline = time.time() + 120
    while lam.get_function_configuration(FunctionName=name).get("State") != "Active":
        if time.time() > deadline:
            raise SystemExit(f"{name} did not become Active")
        time.sleep(1)
    return arn


def wait(probe, timeout, what):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = probe()
        if value:
            return value
        time.sleep(1)
    raise SystemExit(f"DOES NOT HOLD: timed out after {timeout}s waiting for {what}")


def result(holds, observed):
    print(("HOLDS: " if holds else "DOES NOT HOLD: ") + observed)
    sys.exit(0 if holds else 1)
