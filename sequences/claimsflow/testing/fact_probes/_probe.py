"""Shared helpers for the platform fact probes (run inside the dev stack's workstation).

    python3 /seq/testing/fact_probes/P1.py        exit 0 = the fact holds on this image

Each probe creates its own resources with a random suffix and removes what it can.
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
from botocore.exceptions import ClientError

ENDPOINT = os.environ.get("AWS_ENDPOINT_URL", "http://localstack:4566")
CFG = Config(region_name="us-east-1", retries={"max_attempts": 2, "mode": "standard"}, read_timeout=90)
SUFFIX = uuid.uuid4().hex[:8]
ACCOUNT = "000000000000"


def client(service):
    return boto3.client(service, endpoint_url=ENDPOINT, config=CFG)


def role(name="probe-role"):
    iam = client("iam")
    trust = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": [
        "lambda.amazonaws.com", "states.amazonaws.com"]}, "Action": "sts:AssumeRole"}]}
    try:
        return iam.create_role(RoleName=name, AssumeRolePolicyDocument=json.dumps(trust))["Role"]["Arn"]
    except ClientError:
        return iam.get_role(RoleName=name)["Role"]["Arn"]


def function(name, source, timeout=30, env=None):
    """Create a python3.11 Lambda from source text (handler.handler) and wait until it is active."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("handler.py", source)
    lam = client("lambda")
    arn = lam.create_function(FunctionName=name, Runtime="python3.11", Role=role(), Handler="handler.handler",
                              Code={"ZipFile": buf.getvalue()}, Timeout=timeout,
                              Environment={"Variables": dict(env or {}, AWS_ENDPOINT_URL="http://localstack:4566")})["FunctionArn"]
    for _ in range(120):
        if lam.get_function_configuration(FunctionName=name)["State"] == "Active":
            return arn
        time.sleep(0.5)
    raise RuntimeError(f"{name} never became active")


def machine(name, definition):
    return client("stepfunctions").create_state_machine(
        name=name, definition=json.dumps(definition), roleArn=role())["stateMachineArn"]


def wait_execution(arn, timeout=60, until=("SUCCEEDED", "FAILED", "TIMED_OUT", "ABORTED")):
    sfn = client("stepfunctions")
    deadline = time.time() + timeout
    while time.time() < deadline:
        d = sfn.describe_execution(executionArn=arn)
        if d["status"] in until:
            return d
        time.sleep(0.5)
    return sfn.describe_execution(executionArn=arn)


def states_entered(arn):
    events = client("stepfunctions").get_execution_history(executionArn=arn, maxResults=500)["events"]
    return [e["stateEnteredEventDetails"]["name"] for e in events if "stateEnteredEventDetails" in e]


def receive(url, wait=10, n=1):
    sqs = client("sqs")
    deadline = time.time() + wait
    got = []
    while time.time() < deadline and len(got) < n:
        got += sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10, WaitTimeSeconds=1,
                                   AttributeNames=["All"]).get("Messages", [])
    return got


class Report:
    def __init__(self, fact):
        self.fact, self.ok, self.lines = fact, True, []

    def check(self, condition, text):
        self.lines.append(f"  {'ok  ' if condition else 'FAIL'} {text}")
        self.ok = self.ok and bool(condition)

    def note(self, text):
        self.lines.append(f"  note {text}")

    def done(self):
        print(f"{self.fact}: {'HOLDS' if self.ok else 'DOES NOT HOLD'}")
        print("\n".join(self.lines))
        sys.exit(0 if self.ok else 1)
