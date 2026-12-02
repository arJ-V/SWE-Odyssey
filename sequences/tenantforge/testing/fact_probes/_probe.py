"""Shared helpers for the platform fact probes (run in the workstation: python3 /seq/testing/fact_probes/P1.py)."""
import io
import json
import os
import sys
import time
import uuid
import zipfile

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

ENDPOINT = os.environ.get("AWS_ENDPOINT_URL", "http://localstack:4566")
CFG = Config(region_name="us-east-1", retries={"max_attempts": 2, "mode": "standard"}, read_timeout=60)
TAG = uuid.uuid4().hex[:8]
TRUST = json.dumps({"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {
    "Service": ["lambda.amazonaws.com", "states.amazonaws.com"]}, "Action": "sts:AssumeRole"}]})


def client(name):
    return boto3.client(name, endpoint_url=ENDPOINT, config=CFG)


def code(exc):
    return exc.response.get("Error", {}).get("Code", "")


def role(name="probe-role"):
    iam = client("iam")
    try:
        return iam.create_role(RoleName=name, AssumeRolePolicyDocument=TRUST)["Role"]["Arn"]
    except ClientError:
        return iam.get_role(RoleName=name)["Role"]["Arn"]


def function(name, source, timeout=30, env=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("handler.py", source)
    lam = client("lambda")
    try:
        lam.delete_function(FunctionName=name)
    except ClientError:
        pass
    for _ in range(10):
        try:
            lam.create_function(FunctionName=name, Runtime="python3.11", Role=role(), Handler="handler.handler",
                                Code={"ZipFile": buf.getvalue()}, Timeout=timeout,
                                Environment={"Variables": dict(env or {}, AWS_ENDPOINT_URL="http://localstack:4566")})
            break
        except ClientError as exc:
            if code(exc) != "InvalidParameterValueException":
                raise
            time.sleep(1)
    for _ in range(90):
        if lam.get_function_configuration(FunctionName=name)["State"] == "Active":
            return lam.get_function_configuration(FunctionName=name)["FunctionArn"]
        time.sleep(1)
    raise SystemExit(f"function {name} never became active")


def wait(probe, timeout, what):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = probe()
        if value:
            return value
        time.sleep(1)
    raise SystemExit(f"DOES NOT HOLD: timed out waiting for {what}")


def holds(fact, observed):
    print(f"{fact} HOLDS: {observed}")
    sys.exit(0)


def fails(fact, observed):
    print(f"{fact} DOES NOT HOLD: {observed}")
    sys.exit(1)
