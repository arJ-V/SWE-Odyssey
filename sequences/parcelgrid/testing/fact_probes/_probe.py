"""Shared helpers for the platform-fact probes (run inside the workstation as the builder).

    python3 /seq/testing/fact_probes/P1.py        exit 0 = the fact holds on this image

Every probe creates its own resources under the prefix `probe-` and removes them afterwards.
"""

from __future__ import annotations

import io
import json
import os
import sys
import time
import zipfile

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

ENDPOINT = os.environ.get("AWS_ENDPOINT_URL", "http://localstack:4566")
REGION = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")
CFG = Config(region_name=REGION, retries={"max_attempts": 3, "mode": "standard"}, read_timeout=60)
TRUST = {"Version": "2012-10-17", "Statement": [
    {"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}]}


def client(service: str):
    return boto3.client(service, endpoint_url=ENDPOINT, config=CFG)


def say(*parts) -> None:
    print("[probe]", *parts, flush=True)


def finish(holds: bool, observed: str) -> None:
    say("HOLDS" if holds else "DOES NOT HOLD", "-", observed)
    sys.exit(0 if holds else 1)


def wait(probe, timeout: float, interval: float = 1.0):
    deadline = time.monotonic() + timeout
    while True:
        value = probe()
        if value or time.monotonic() >= deadline:
            return value
        time.sleep(interval)


def role(name: str) -> str:
    iam = client("iam")
    try:
        return iam.create_role(RoleName=name, AssumeRolePolicyDocument=json.dumps(TRUST))["Role"]["Arn"]
    except ClientError:
        return iam.get_role(RoleName=name)["Role"]["Arn"]


def function(name: str, source: str, env: dict | None = None) -> str:
    """Create (or replace) a python3.11 function whose module `handler.py` is `source`."""
    lam = client("lambda")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("handler.py", source)
    drop_function(name)
    variables = {"AWS_ENDPOINT_URL": "http://localstack:4566", **(env or {})}
    arn = lam.create_function(FunctionName=name, Runtime="python3.11", Handler="handler.handler",
                              Role=role(f"{name}-role"), Code={"ZipFile": buffer.getvalue()}, Timeout=30,
                              Environment={"Variables": variables})["FunctionArn"]
    lam.get_waiter("function_active_v2").wait(FunctionName=name, WaiterConfig={"Delay": 1, "MaxAttempts": 90})
    return arn


def drop_function(name: str) -> None:
    lam = client("lambda")
    try:
        for mapping in lam.list_event_source_mappings(FunctionName=name).get("EventSourceMappings", []):
            lam.delete_event_source_mapping(UUID=mapping["UUID"])
        lam.delete_function(FunctionName=name)
    except ClientError:
        pass
    try:
        client("iam").delete_role(RoleName=f"{name}-role")
    except ClientError:
        pass


def table(name: str, *, sort: bool = False, stream: bool = False, ttl: str | None = None, gsi: bool = False) -> dict:
    ddb = client("dynamodb")
    drop_table(name)
    attrs, schema = [{"AttributeName": "PK", "AttributeType": "S"}], [{"AttributeName": "PK", "KeyType": "HASH"}]
    if sort:
        attrs.append({"AttributeName": "SK", "AttributeType": "S"})
        schema.append({"AttributeName": "SK", "KeyType": "RANGE"})
    args: dict = {}
    if gsi:
        attrs += [{"AttributeName": "GSI1PK", "AttributeType": "S"}, {"AttributeName": "GSI1SK", "AttributeType": "S"}]
        args["GlobalSecondaryIndexes"] = [{"IndexName": "GSI1", "Projection": {"ProjectionType": "ALL"}, "KeySchema": [
            {"AttributeName": "GSI1PK", "KeyType": "HASH"}, {"AttributeName": "GSI1SK", "KeyType": "RANGE"}]}]
    if stream:
        args["StreamSpecification"] = {"StreamEnabled": True, "StreamViewType": "NEW_AND_OLD_IMAGES"}
    desc = ddb.create_table(TableName=name, KeySchema=schema, AttributeDefinitions=attrs,
                            BillingMode="PAY_PER_REQUEST", **args)["TableDescription"]
    ddb.get_waiter("table_exists").wait(TableName=name, WaiterConfig={"Delay": 1, "MaxAttempts": 60})
    if ttl:
        ddb.update_time_to_live(TableName=name, TimeToLiveSpecification={"Enabled": True, "AttributeName": ttl})
    return ddb.describe_table(TableName=name)["Table"]


def drop_table(name: str) -> None:
    try:
        client("dynamodb").delete_table(TableName=name)
    except ClientError:
        pass


def scan(name: str) -> list[dict]:
    ddb, items, args = client("dynamodb"), [], {}
    while True:
        page = ddb.scan(TableName=name, ConsistentRead=True, **args)
        items += page.get("Items", [])
        if "LastEvaluatedKey" not in page:
            return items
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def mapping_enabled(uuid: str, timeout: float = 60) -> bool:
    lam = client("lambda")
    return bool(wait(lambda: lam.get_event_source_mapping(UUID=uuid).get("State") == "Enabled", timeout, 0.5))


# A function that logs every invocation to a table: one item per invocation with the ids it saw.
# It raises while the batch contains an id starting with "poison" unless the item PK=ALLOW exists;
# with PARTIAL=1 it reports the poison record as a batch item failure instead.
LOGGER = r'''
import base64, json, os, time, uuid
import boto3
ddb = boto3.client("dynamodb", endpoint_url=os.environ["AWS_ENDPOINT_URL"])
TABLE = os.environ["LOG_TABLE"]

def _ids(event):
    out = []
    for r in event.get("Records", []):
        if "kinesis" in r:
            out.append((base64.b64decode(r["kinesis"]["data"]).decode(), r["kinesis"]["sequenceNumber"]))
        elif "dynamodb" in r:
            keys = r["dynamodb"]["Keys"]
            out.append((r["eventName"] + ":" + keys["PK"]["S"], r["dynamodb"]["SequenceNumber"]))
        else:
            out.append((r.get("body", "?"), r.get("messageId", "?")))
    return out

def handler(event, context):
    ids = _ids(event)
    ddb.put_item(TableName=TABLE, Item={
        "PK": {"S": "INV#%015d#%s" % (int(time.time() * 1000), uuid.uuid4().hex[:6])},
        "ids": {"S": json.dumps([i for i, _ in ids])},
        "raw": {"S": json.dumps(event)[:300000]}})
    poison = [(i, s) for i, s in ids if i.startswith("poison")]
    allowed = "Item" in ddb.get_item(TableName=TABLE, Key={"PK": {"S": "ALLOW"}}, ConsistentRead=True)
    if poison and not allowed:
        if os.environ.get("PARTIAL") == "1":
            return {"batchItemFailures": [{"itemIdentifier": poison[0][1]}]}
        raise RuntimeError("poison record in batch")
    return {"batchItemFailures": []}
'''


def invocations(log_table: str) -> list[list[str]]:
    rows = sorted((r for r in scan(log_table) if r["PK"]["S"].startswith("INV#")), key=lambda r: r["PK"]["S"])
    return [json.loads(r["ids"]["S"]) for r in rows]


def raw_events(log_table: str) -> list[dict]:
    rows = sorted((r for r in scan(log_table) if r["PK"]["S"].startswith("INV#")), key=lambda r: r["PK"]["S"])
    return [json.loads(r["raw"]["S"]) for r in rows]
