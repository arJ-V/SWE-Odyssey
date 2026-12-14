"""The apply journal and state provenance.

Every `planectl apply` sends one event to the SQS queue tp-apply-journal: the stack, what the plan
changed and the resource ids the state holds afterwards. The deploy role may send to the journal and
nothing else; security reads it (the audit trail).

Every state object version that `planectl apply` or `planectl migrate` writes is recorded in
_planectl/provenance/<env>/<service>.json in tp-tfstate, also when an apply fails part way.
`planectl verify` compares the record with the state object's version history (H5,
docs/adr/0006-state-changes.md).
"""

from __future__ import annotations

import datetime
import json
import os

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from planectl import JOURNAL_QUEUE, REGION, STATE_BUCKET, backend

_CONFIG = Config(region_name=REGION, retries={"max_attempts": 5, "mode": "standard"}, connect_timeout=10,
                 read_timeout=60)
_clients: dict = {}


def client(service: str):
    if service not in _clients:
        _clients[service] = boto3.client(service, endpoint_url=os.environ.get("AWS_ENDPOINT_URL"), config=_CONFIG)
    return _clients[service]


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _code(exc: ClientError) -> str:
    return exc.response.get("Error", {}).get("Code", "")


# --- the journal ------------------------------------------------------------------------------------

def send(event: dict) -> None:
    sqs = client("sqs")
    url = sqs.get_queue_url(QueueName=JOURNAL_QUEUE)["QueueUrl"]
    sqs.send_message(QueueUrl=url, MessageBody=json.dumps(event, sort_keys=True))


def caller() -> str:
    try:
        return client("sts").get_caller_identity()["Arn"]
    except ClientError:
        return "unknown"


# --- state objects ------------------------------------------------------------------------------------

def read_json(key: str) -> dict | None:
    try:
        body = client("s3").get_object(Bucket=STATE_BUCKET, Key=key)["Body"].read()
    except ClientError as exc:
        if _code(exc) in ("NoSuchKey", "404", "NotFound"):
            return None
        raise
    return json.loads(body) if body.strip() else {}


def write_json(key: str, doc: dict) -> None:
    client("s3").put_object(Bucket=STATE_BUCKET, Key=key, Body=json.dumps(doc, indent=1, sort_keys=True).encode(),
                            ContentType="application/json")


def versions(key: str) -> list[dict]:
    """Every version of a state object, oldest first: {version_id, modified, delete_marker}."""
    found = []
    paginator = client("s3").get_paginator("list_object_versions")
    for page in paginator.paginate(Bucket=STATE_BUCKET, Prefix=key):
        for item in page.get("Versions", []):
            if item["Key"] == key:
                found.append({"version_id": item["VersionId"], "modified": item["LastModified"].isoformat(),
                              "delete_marker": False})
        for item in page.get("DeleteMarkers", []):
            if item["Key"] == key:
                found.append({"version_id": item["VersionId"], "modified": item["LastModified"].isoformat(),
                              "delete_marker": True})
    # S3 lists the versions of a key newest first.
    return list(reversed(found))


def version_ids(key: str) -> list[str]:
    return [v["version_id"] for v in versions(key)]


def record_versions(key: str, new_ids: list[str], *, by: str, stack: str, outcome: str, detail: str = "") -> None:
    if not new_ids:
        return
    path = backend.provenance_key(key)
    record = read_json(path) or {"state_key": key, "versions": []}
    known = {v.get("version_id") for v in record.get("versions", [])}
    stamp = now()
    for vid in new_ids:
        if vid not in known:
            record["versions"].append({"version_id": vid, "by": by, "stack": stack, "outcome": outcome,
                                       "time": stamp, **({"detail": detail} if detail else {})})
    write_json(path, record)


def provenance(key: str) -> dict | None:
    return read_json(backend.provenance_key(key))


def state_resources(key: str) -> list[dict]:
    """Managed resources in a state object: address, type and the ids an auditor needs."""
    state = read_json(key) or {}
    found = []
    for res in state.get("resources", []):
        if res.get("mode") != "managed":
            continue
        base = (res["module"] + "." if res.get("module") else "") + f"{res['type']}.{res['name']}"
        for inst in res.get("instances", []):
            index = inst.get("index_key")
            address = base if index is None else (f'{base}["{index}"]' if isinstance(index, str) else f"{base}[{index}]")
            attrs = inst.get("attributes") or {}
            entry = {"address": address, "type": res["type"], "id": attrs.get("id")}
            for extra in ("arn", "unique_id", "key_id"):
                if attrs.get(extra):
                    entry[extra] = attrs[extra]
            found.append(entry)
    return found
