"""Shared helpers for the platform fact probes. Run a probe in the workstation:

    devstack.py sh sequences/fleetpulse -- python3 /seq/testing/fact_probes/P1.py

Each probe creates its own resources (names end in a random suffix), prints what it observed and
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
CONFIG = Config(region_name="us-east-1", retries={"max_attempts": 3, "mode": "standard"}, read_timeout=90)
TAG = uuid.uuid4().hex[:8]
LAMBDA_TRUST = json.dumps({"Version": "2012-10-17", "Statement": [
    {"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}]})


def client(service):
    return boto3.client(service, endpoint_url=ENDPOINT, config=CONFIG)


def wait(probe, timeout, interval=1.0):
    deadline = time.monotonic() + timeout
    while True:
        value = probe()
        if value or time.monotonic() >= deadline:
            return value
        time.sleep(interval)


def make_function(name, source, env=None, timeout=30):
    """A python3.11 function from one source string (handler.handler)."""
    iam, lam = client("iam"), client("lambda")
    role = iam.create_role(RoleName=f"{name}-role", AssumeRolePolicyDocument=LAMBDA_TRUST)["Role"]["Arn"]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("handler.py", source)
    variables = {"AWS_ENDPOINT_URL": "http://localstack:4566"}
    variables.update(env or {})
    arn = lam.create_function(FunctionName=name, Runtime="python3.11", Role=role, Handler="handler.handler",
                              Code={"ZipFile": buffer.getvalue()}, Timeout=timeout,
                              Environment={"Variables": variables})["FunctionArn"]
    wait(lambda: lam.get_function_configuration(FunctionName=name)["State"] == "Active", 90)
    return arn


def result(fact, holds, observed):
    print(f"{fact}: {'HOLDS' if holds else 'DOES NOT HOLD'} - {observed}")
    sys.exit(0 if holds else 1)
