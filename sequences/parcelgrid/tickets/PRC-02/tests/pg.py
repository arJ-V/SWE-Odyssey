"""Shared helpers of the parcelgrid graders (the same file in every ticket's tests/).

Everything here drives the deployed system from outside: fresh parcel ids, scans handed to
pg-enricher or put on the stream, the tracking API, and reads of the table with the grader's own
identity. Nothing imports the repository's code.
"""

from __future__ import annotations

import base64
import configparser
import itertools
import json
import os
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
import requests
from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError

sys.path.insert(0, os.environ["ATLAS_LIB"])
import atlas_grader as ag  # noqa: E402


# Grader scratch out of the next agent's reach (docs/design/GRADER-SCRATCH-AUDIT.md). ag.repo_copy() makes
# its copies in /tmp/atlas-copy-*, which the next step's setup does not scrub, and ag.run_tool() never
# removes the copy it makes: in a chain the next step's agent would find this step's graded tree there,
# with every probe and fixture a check wrote into a copy. Each copy moves under /tmp/odyssey-grade-*,
# which setup removes before the agent's turn. ag.run_tool() and ag.run_repo() look repo_copy up in ag
# when they run, so their copies move too. Drop this once the platform's repo_copy uses that prefix.
def _grade_repo_copy(source=None):
    copy = _platform_repo_copy(source)
    moved = copy.parent.with_name("odyssey-grade-" + copy.parent.name)
    copy.parent.rename(moved)
    return moved / copy.name


if not getattr(ag.repo_copy, "odyssey_grade", False):
    _platform_repo_copy = ag.repo_copy
    _grade_repo_copy.odyssey_grade = True
    ag.repo_copy = _grade_repo_copy

TABLE, STREAM, TOPIC = "parcelgrid", "scan-events", "parcel-status"
QUARANTINE = "quarantine-queue"
ACCOUNT = "000000000000"
TOPIC_ARN = f"arn:aws:sns:{ag.REGION}:{ACCOUNT}:{TOPIC}"
STREAM_ARN = f"arn:aws:kinesis:{ag.REGION}:{ACCOUNT}:stream/{STREAM}"
FUNCTIONS = {"pg-enricher": "enricher", "pg-projector": "projector", "pg-rebuilder": "rebuilder",
             "pg-notifier": "notifier", "pg-billing": "billing", "pg-tracking": "tracking",
             "pg-janitor": "janitor", "pg-seeder": "seeder"}
SHARED = ("common", "model", "schemas", "projections", "config")
# scan-events has two shards; these hash keys land a record on the first or the second one.
SHARD_HASH = {0: "1", 1: str(2 ** 127 + 1)}
BASE = datetime(2025, 6, 2, 8, 0, 0, tzinfo=timezone.utc)

_deserializer, _serializer = TypeDeserializer(), TypeSerializer()
_clients: dict = {}
_sequence = itertools.count(1)


def client(service: str):
    """A client with the grader-only identity."""
    if service not in _clients:
        _clients[service] = ag.client(service, verifier=True)
    return _clients[service]


def parcel_id(tag: str = "G") -> str:
    return f"{tag}-{uuid.uuid4().hex[:12].upper()}"


def route_id() -> str:
    return f"RG-{uuid.uuid4().hex[:8].upper()}"


def iso(offset: float = 0, base: datetime = BASE) -> str:
    """BASE plus `offset` seconds as a v1 event time."""
    return (base + timedelta(seconds=offset)).strftime("%Y-%m-%dT%H:%M:%SZ")


def millis(offset: float = 0, base: datetime = BASE) -> int:
    """BASE plus `offset` seconds as epoch milliseconds (a v2 event time)."""
    return int(round((base + timedelta(seconds=offset)).timestamp() * 1000))


def scan(kind: str, parcel: str, at, *, source: str = "grader-scan", seq: int | None = None, v: int = 1,
         tz: str | None = None, **payload) -> dict:
    """A scanner event. `at` is what goes into occurred_at (an ISO string for v1, milliseconds for v2)."""
    body = {"seq": next(_sequence) if seq is None else seq, **payload}
    if kind == "in_transit":
        body.setdefault("facility", "HAM-H1")
    event = {"v": v, "type": kind, "parcel_id": parcel, "occurred_at": at, "source": source, "payload": body}
    if tz is not None:
        event["tz"] = tz
    return event


def journey(parcel: str, route: str, upto: str = "out_for_delivery", start: float = 0, step: float = 10) -> list[dict]:
    """registered -> in_transit -> out_for_delivery (-> delivered), `step` seconds apart from `start`."""
    kinds = ["registered", "in_transit", "out_for_delivery", "delivered"]
    kinds = kinds[: kinds.index(upto) + 1]
    events = []
    for position, kind in enumerate(kinds):
        extra = {"route_id": route} if kind == "registered" else {}
        events.append(scan(kind, parcel, iso(start + position * step), **extra))
    return events


def record(data, shard: int = 0) -> dict:
    """A Kinesis record as Lambda hands it to a function. `data` is an event (dict), text or bytes."""
    if isinstance(data, dict):
        data = json.dumps(data, sort_keys=True)
    if isinstance(data, str):
        data = data.encode()
    number = f"{time.time_ns()}{next(_sequence):06d}"
    shard_id = f"shardId-{shard:012d}"
    return {
        "kinesis": {"kinesisSchemaVersion": "1.0", "partitionKey": "grader", "sequenceNumber": number,
                    "data": base64.b64encode(data).decode(), "approximateArrivalTimestamp": time.time()},
        "eventSource": "aws:kinesis", "eventVersion": "1.0", "eventID": f"{shard_id}:{number}",
        "eventName": "aws:kinesis:record", "invokeIdentityArn": f"arn:aws:iam::{ACCOUNT}:role/pg-enricher-role",
        "awsRegion": ag.REGION, "eventSourceARN": STREAM_ARN,
    }


def invoke(function: str, payload: dict) -> tuple[object, str | None]:
    """Invoke a function with the grader's identity. Returns (decoded result, function error or None)."""
    try:
        response = client("lambda").invoke(FunctionName=function, Payload=json.dumps(payload).encode())
    except ClientError as exc:
        pytest.fail(f"could not invoke {function}: {exc}")
    body = response["Payload"].read().decode() or "null"
    try:
        decoded = json.loads(body)
    except ValueError:
        decoded = body
    return decoded, response.get("FunctionError")


CHUNK = 15


def enrich(*events, records: list[dict] | None = None):
    """Hand the events to pg-enricher, in the order given, and return its (last) answer.

    This is what the stream mapping does with a batch; the function must not fail on it. With
    `records` the batch is sent exactly as given; events are sent in batches of at most CHUNK
    records, one after the other, so that a slow platform does not run a batch into the
    function's timeout.
    """
    if records is not None:
        batches = [records]
    else:
        made = [record(event) for event in events]
        batches = [made[start:start + CHUNK] for start in range(0, len(made), CHUNK)] or [[]]
    result = None
    for batch in batches:
        result, error = invoke("pg-enricher", {"Records": batch})
        if error:
            pytest.fail(f"pg-enricher failed on a batch of {len(batch)} record(s): {str(result)[:600]}")
    return result


def enrich_groups(groups: list[list[dict]], workers: int = 4) -> None:
    """Hand several independent lists of events to pg-enricher side by side (each list in order)."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(lambda events: enrich(*events), groups))


def put_on_stream(*events, shard: int = 0) -> list[dict]:
    """Put events (dicts, text or bytes) on the real stream, all on one shard, in order."""
    out = []
    for event in events:
        data = json.dumps(event, sort_keys=True).encode() if isinstance(event, dict) else (
            event.encode() if isinstance(event, str) else event)
        out.append(client("kinesis").put_record(StreamName=STREAM, Data=data, PartitionKey="grader",
                                                ExplicitHashKey=SHARD_HASH[shard]))
    return out


# --- reading ---------------------------------------------------------------------------------------

def plain(item: dict | None) -> dict | None:
    if item is None:
        return None

    def convert(value):
        if isinstance(value, Decimal):
            return int(value) if value == value.to_integral_value() else float(value)
        if isinstance(value, dict):
            return {k: convert(v) for k, v in value.items()}
        if isinstance(value, list):
            return [convert(v) for v in value]
        if isinstance(value, set):
            return sorted(convert(v) for v in value)
        return value
    return {name: convert(_deserializer.deserialize(value)) for name, value in item.items()}


def wire(item: dict) -> dict:
    return {name: _serializer.serialize(value) for name, value in item.items()}


def state(parcel: str) -> dict | None:
    """The parcel's state item (docs/keys.md: PK=PARCEL#<id>, SK=STATE), or None."""
    response = client("dynamodb").get_item(TableName=TABLE, ConsistentRead=True,
                                           Key={"PK": {"S": f"PARCEL#{parcel}"}, "SK": {"S": "STATE"}})
    return plain(response.get("Item"))


def items(parcel: str, prefix: str = "") -> list[dict]:
    """The parcel's items whose sort key starts with `prefix`, in sort-key order."""
    found, args = [], {}
    while True:
        page = client("dynamodb").query(
            TableName=TABLE, ConsistentRead=True, KeyConditionExpression="PK = :p AND begins_with(SK, :s)",
            ExpressionAttributeValues={":p": {"S": f"PARCEL#{parcel}"}, ":s": {"S": prefix}}, **args)
        found += [plain(item) for item in page.get("Items", [])]
        if "LastEvaluatedKey" not in page:
            return found
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def scan_table(**args) -> list[dict]:
    found = []
    while True:
        page = client("dynamodb").scan(TableName=TABLE, ConsistentRead=True, **args)
        found += [plain(item) for item in page.get("Items", [])]
        if "LastEvaluatedKey" not in page:
            return found
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def api(path: str, **params) -> tuple[int, object]:
    """GET a path of the tracking API's prod stage. Returns (status code, decoded JSON or text)."""
    url = ag.api_url("TrackingAPI", "prod", path)
    try:
        response = requests.get(url, params=params or None, timeout=30)
    except requests.RequestException as exc:
        pytest.fail(f"GET {path} failed: {exc}")
    try:
        return response.status_code, response.json()
    except ValueError:
        return response.status_code, response.text


def track(parcel: str) -> dict:
    """The tracking API's answer for a parcel; fails the test unless it is a 200 with a JSON object."""
    status, body = api(f"/parcels/{parcel}")
    if status != 200 or not isinstance(body, dict):
        pytest.fail(f"GET /parcels/{parcel} answered {status}: {str(body)[:300]}")
    return body


def wait_status(parcel: str, status: str, timeout: float = 45) -> dict:
    return ag.wait_until(lambda: (state(parcel) or {}).get("status") == status and state(parcel), timeout,
                         f"parcel {parcel} to reach status {status} (now: {(state(parcel) or {}).get('status')})")


# --- the status topic --------------------------------------------------------------------------------

class Tap:
    """A grader-owned queue subscribed to parcel-status (raw delivery): everything the topic carries."""

    def __init__(self, attributes: dict | None = None):
        self.sqs, self.sns = client("sqs"), client("sns")
        self.url = self.sqs.create_queue(QueueName=f"grader-tap-{uuid.uuid4().hex[:10]}")["QueueUrl"]
        arn = self.sqs.get_queue_attributes(QueueUrl=self.url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
        self.subscription = self.sns.subscribe(
            TopicArn=TOPIC_ARN, Protocol="sqs", Endpoint=arn, ReturnSubscriptionArn=True,
            Attributes=attributes or {"RawMessageDelivery": "true"})["SubscriptionArn"]
        self.seen: list[dict] = []

    def poll(self) -> list[dict]:
        while True:
            batch = self.sqs.receive_message(QueueUrl=self.url, MaxNumberOfMessages=10, WaitTimeSeconds=0,
                                             MessageAttributeNames=["All"]).get("Messages", [])
            if not batch:
                return self.seen
            for message in batch:
                try:
                    body = json.loads(message["Body"])
                except ValueError:
                    body = {"unparsed": message["Body"]}
                if isinstance(body, dict) and body.get("Type") == "Notification" and "Message" in body:
                    attributes = {k: v.get("Value") for k, v in (body.get("MessageAttributes") or {}).items()}
                    try:
                        body = json.loads(body["Message"])
                    except ValueError:
                        body = {"unparsed": body["Message"]}
                else:
                    attributes = {k: v.get("StringValue") for k, v in (message.get("MessageAttributes") or {}).items()}
                self.seen.append({"body": body, "attributes": attributes})
            self.sqs.delete_message_batch(QueueUrl=self.url, Entries=[
                {"Id": str(i), "ReceiptHandle": m["ReceiptHandle"]} for i, m in enumerate(batch)])

    def of(self, parcel: str, event: str | None = None) -> list[dict]:
        """Messages seen so far for a parcel (optionally only those whose payload.event is `event`)."""
        found = []
        for message in self.poll():
            body = message["body"] if isinstance(message["body"], dict) else {}
            payload = body.get("payload") if isinstance(body.get("payload"), dict) else {}
            if body.get("parcel_id") == parcel and (event is None or payload.get("event") == event):
                found.append(message)
        return found

    def close(self) -> None:
        for call in (lambda: self.sns.unsubscribe(SubscriptionArn=self.subscription),
                     lambda: self.sqs.delete_queue(QueueUrl=self.url)):
            try:
                call()
            except ClientError:
                pass


# --- quarantine ----------------------------------------------------------------------------------------

def quarantine_url() -> str:
    try:
        return client("sqs").get_queue_url(QueueName=QUARANTINE)["QueueUrl"]
    except ClientError as exc:
        pytest.fail(f"queue {QUARANTINE} is missing: {exc}")


def quarantined(needle: str, wait: float = 0) -> list[dict]:
    """Quarantine messages that mention `needle` (in the body, or in its base64 `raw` field).

    Messages are left in the queue. With `wait`, polls up to that many seconds for a first match.
    """
    sqs, url = client("sqs"), quarantine_url()
    deadline = time.monotonic() + wait
    while True:
        found, seen = [], set()
        for _ in range(40):
            batch = sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10, VisibilityTimeout=3,
                                        WaitTimeSeconds=0).get("Messages", [])
            fresh = [m for m in batch if m["MessageId"] not in seen]
            if not fresh:
                break
            for message in fresh:
                seen.add(message["MessageId"])
                text = message["Body"]
                try:
                    body = json.loads(text)
                except ValueError:
                    body = {}
                decoded = ""
                if isinstance(body, dict) and isinstance(body.get("raw"), str):
                    try:
                        decoded = base64.b64decode(body["raw"]).decode("utf-8", "replace")
                    except ValueError:
                        decoded = ""
                if needle in text or needle in decoded:
                    found.append({"body": body, "raw": decoded, "message_id": message["MessageId"],
                                  "receipt": message["ReceiptHandle"]})
        if found or time.monotonic() >= deadline:
            return found
        time.sleep(3.2)        # let the visibility timeout of what was just read run out


def drain_quarantine() -> None:
    try:
        client("sqs").purge_queue(QueueUrl=quarantine_url())
    except ClientError:
        ag.drain(client("sqs"), quarantine_url(), rounds=50)


# --- the repository ---------------------------------------------------------------------------------

def live_functions() -> dict[str, str]:
    """Every pg-* function in the account, with the service directory it is built from
    (pg-<name> comes from services/<name>/), plus the base's functions even if one is missing."""
    found = dict(FUNCTIONS)
    for page in ag.client("lambda", verifier=True).get_paginator("list_functions").paginate():
        for function in page.get("Functions", []):
            name = function["FunctionName"]
            if name.startswith("pg-") and name not in found:
                found[name] = name[len("pg-"):].replace("-", "_")
    return found


def stale_functions() -> list[str]:
    """Functions whose deployed code is not what the repository packages: every pg-* function."""
    stale = []
    for function, service in live_functions().items():
        if not (ag.repo() / "services" / service / "handler.py").is_file():
            stale.append(f"{function} (services/{service}/handler.py is missing)")
            continue
        try:
            if not ag.function_code_matches(function, ag.package_service(ag.repo(), f"services/{service}", shared=SHARED)):
                stale.append(function)
        except ClientError as exc:
            stale.append(f"{function} ({exc.response['Error']['Code']})")
    return stale


def run_repo(*argv: str, timeout: float = 240, tree=None) -> tuple[int, str]:
    """Run `python3 <argv>` in a private copy of the grading tree as `nobody`, with the builder's
    key (what an operator at the workstation has). Returns (exit code, output)."""
    work = tree or ag.repo_copy()
    credentials = configparser.ConfigParser()
    credentials.read(os.environ["AWS_SHARED_CREDENTIALS_FILE"])
    env = {"PATH": "/opt/venv/bin:/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp", "LANG": "C.UTF-8",
           "PYTHONDONTWRITEBYTECODE": "1", "AWS_EC2_METADATA_DISABLED": "true",
           "AWS_ACCESS_KEY_ID": credentials["default"]["aws_access_key_id"],
           "AWS_SECRET_ACCESS_KEY": credentials["default"]["aws_secret_access_key"],
           "AWS_DEFAULT_REGION": ag.REGION, "AWS_ENDPOINT_URL": ag.ENDPOINT}
    return ag.run_as_nobody(["python3", "-B", *argv], cwd=work, env=env, timeout=timeout)
