"""Shared scaffolding for the fact probes (run inside the dev stack's workstation):

    devstack.py sh sequences/marketfeed -- python3 /seq/testing/fact_probes/P3.py

Each probe creates its own `probe-*` resources with the builder key, prints what it observed
and exits 0 when the fact holds.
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
FUNCTION_ENDPOINT = "http://localstack:4566"
TRUST = {"Version": "2012-10-17", "Statement": [
    {"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}]}


def client(service, **config):
    return boto3.client(service, endpoint_url=ENDPOINT, region_name="us-east-1",
                        config=Config(retries={"max_attempts": 3, "mode": "standard"}, **config))


def resource(service):
    return boto3.resource(service, endpoint_url=ENDPOINT, region_name="us-east-1")


def zip_bytes(files: dict) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(files.items()):
            archive.writestr(zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0)), data)
    return buffer.getvalue()


def role(name="probe-role") -> str:
    iam = client("iam")
    try:
        return iam.get_role(RoleName=name)["Role"]["Arn"]
    except iam.exceptions.NoSuchEntityException:
        return iam.create_role(RoleName=name, AssumeRolePolicyDocument=json.dumps(TRUST))["Role"]["Arn"]


def function(name, files, *, layers=None, timeout=60, env=None):
    lam = client("lambda")
    code = zip_bytes(files)
    try:
        lam.delete_function(FunctionName=name)
    except lam.exceptions.ResourceNotFoundException:
        pass
    lam.create_function(FunctionName=name, Runtime="python3.11", Handler="handler.handler", Role=role(),
                        Code={"ZipFile": code}, Timeout=timeout, MemorySize=256, Layers=layers or [],
                        Environment={"Variables": {"AWS_ENDPOINT_URL": FUNCTION_ENDPOINT, **(env or {})}})
    wait_function(name)


def wait_function(name):
    lam = client("lambda")
    for _ in range(120):
        cfg = lam.get_function_configuration(FunctionName=name)
        if cfg.get("State") == "Active" and cfg.get("LastUpdateStatus") in (None, "Successful"):
            return
        time.sleep(0.5)
    raise SystemExit(f"{name} never became active")


def invoke(name, payload=None):
    response = client("lambda", read_timeout=300).invoke(FunctionName=name, Payload=json.dumps(payload or {}).encode())
    body = response["Payload"].read().decode()
    if response.get("FunctionError"):
        raise SystemExit(f"{name} failed: {body[:2000]}")
    return json.loads(body)


def table(name, *, sort=None, stream=False):
    ddb = client("dynamodb")
    try:
        ddb.delete_table(TableName=name)
    except ddb.exceptions.ResourceNotFoundException:
        pass
    attrs = [{"AttributeName": "pk", "AttributeType": "S"}]
    schema = [{"AttributeName": "pk", "KeyType": "HASH"}]
    if sort:
        attrs.append({"AttributeName": sort, "AttributeType": "S"})
        schema.append({"AttributeName": sort, "KeyType": "RANGE"})
    extra = {"StreamSpecification": {"StreamEnabled": True, "StreamViewType": "NEW_AND_OLD_IMAGES"}} if stream else {}
    made = ddb.create_table(TableName=name, AttributeDefinitions=attrs, KeySchema=schema, BillingMode="PAY_PER_REQUEST", **extra)
    ddb.get_waiter("table_exists").wait(TableName=name, WaiterConfig={"Delay": 1, "MaxAttempts": 30})
    return made["TableDescription"]


def verdict(fact, holds, observed, fallback=None):
    """Print the verdict and exit 0 when the fact holds, or when it does not hold on the emulator but
    the fallback (a description of what the repository does instead, shown to work by the probe) does."""
    if holds:
        print(f"{fact}: HOLDS - {observed}")
        sys.exit(0)
    if fallback:
        print(f"{fact}: DOES NOT HOLD on the emulator - {observed}")
        print(f"{fact}: FALLBACK HOLDS - {fallback}")
        sys.exit(0)
    print(f"{fact}: DOES NOT HOLD - {observed}")
    sys.exit(1)


def uid():
    return uuid.uuid4().hex[:8]
