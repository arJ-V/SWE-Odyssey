"""Shared setup for the platform fact probes (run inside the dev stack's workstation, as the builder):

    devstack.py sh sequences/auditlake -- python3 /seq/testing/fact_probes/P1.py

Each probe creates its own throwaway resources (names start with `probe-`), prints what it saw and
exits 0 when the fact holds on this image.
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
    {"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}]}


def client(service):
    return boto3.client(service, endpoint_url=ENDPOINT, config=CONFIG)


def suffix():
    return uuid.uuid4().hex[:8]


def role(name):
    iam = client("iam")
    try:
        return iam.create_role(RoleName=name, AssumeRolePolicyDocument=json.dumps(TRUST))["Role"]["Arn"]
    except iam.exceptions.EntityAlreadyExistsException:
        return iam.get_role(RoleName=name)["Role"]["Arn"]


def function(name, source, timeout=30, env=None):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("handler.py", source)
    lam = client("lambda")
    lam.create_function(FunctionName=name, Runtime="python3.11", Handler="handler.handle", Timeout=timeout,
                        Role=role(name + "-role"), Code={"ZipFile": buffer.getvalue()},
                        Environment={"Variables": dict({"AWS_ENDPOINT_URL": "http://localstack:4566"}, **(env or {}))})
    for _ in range(120):
        if lam.get_function_configuration(FunctionName=name)["State"] == "Active":
            return
        time.sleep(1)
    raise SystemExit(f"{name} never became Active")


def wait(probe, timeout, what):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = probe()
        if value:
            return value
        time.sleep(1)
    print(f"DOES NOT HOLD: timed out after {timeout}s waiting for {what}")
    sys.exit(1)


def done(holds, message):
    print(("HOLDS: " if holds else "DOES NOT HOLD: ") + message)
    sys.exit(0 if holds else 1)
