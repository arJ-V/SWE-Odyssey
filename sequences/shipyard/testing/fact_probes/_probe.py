"""Shared helpers for the platform fact probes (run in the workstation: python3 /seq/testing/fact_probes/P1.py)."""
import io
import json
import os
import time
import uuid
import zipfile

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

ENDPOINT = os.environ.get("AWS_ENDPOINT_URL", "http://localstack:4566")
CFG = Config(region_name="us-east-1", retries={"max_attempts": 1, "mode": "standard"}, read_timeout=120)
TRUST = {"Version": "2012-10-17", "Statement": [
    {"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}]}


def client(service):
    return boto3.client(service, endpoint_url=ENDPOINT, config=CFG)


def suffix():
    return uuid.uuid4().hex[:8]


def zip_bytes(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(files.items()):
            archive.writestr(zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0)), data)
    return buffer.getvalue()


HANDLER = """import os
def handler(event, context):
    return {"marker": %r, "value": os.environ.get("VALUE"), "version": context.function_version}
"""


def role():
    iam = client("iam")
    try:
        return iam.get_role(RoleName="probe-role")["Role"]["Arn"]
    except ClientError:
        return iam.create_role(RoleName="probe-role", AssumeRolePolicyDocument=json.dumps(TRUST))["Role"]["Arn"]


def make_function(name, marker="m0", value="v0"):
    lam = client("lambda")
    lam.create_function(FunctionName=name, Runtime="python3.11", Handler="handler.handler", Role=role(),
                        Code={"ZipFile": zip_bytes({"handler.py": HANDLER % marker})},
                        Environment={"Variables": {"VALUE": value}})
    settle(name)
    return lam


def settle(name, timeout=60):
    lam = client("lambda")
    start = time.monotonic()
    while True:
        cfg = lam.get_function_configuration(FunctionName=name)
        if cfg.get("State") == "Active" and cfg.get("LastUpdateStatus") in (None, "Successful"):
            return time.monotonic() - start
        if time.monotonic() - start > timeout:
            raise TimeoutError(name)
        time.sleep(0.005)


def invoke(name, qualifier=None):
    args = {"Qualifier": qualifier} if qualifier else {}
    response = client("lambda").invoke(FunctionName=name, Payload=b"{}", **args)
    return json.loads(response["Payload"].read()), response.get("ExecutedVersion")


def verdict(holds, text):
    print(("HOLDS: " if holds else "DOES NOT HOLD: ") + text)
    raise SystemExit(0 if holds else 1)
