"""fp-stream-drill: the stream drill proxy (docs/runbooks/fault-drills.md).

It sits behind StreamDrillAPI and speaks the Kinesis JSON protocol for PutRecords and PutRecord.
Writers that are pointed at it (STREAM_ENDPOINT_URL) reach the real stream through it. While a
drill is on, it answers PutRecords the way the stream does when shards are throttled: HTTP 200,
with a share of the entries carrying ErrorCode ProvisionedThroughputExceededException instead of
a sequence number. Those records are not written. The drill is the JSON document in the SSM
parameter /fleetpulse/drill/stream: {"fail_pct": 0-100, "until": <epoch seconds, optional>}.
"""

from __future__ import annotations

import base64
import json
import os
import random
import time

from common import aws

DRILL_PARAMETER = "/fleetpulse/drill/stream"
THROTTLED = {"ErrorCode": "ProvisionedThroughputExceededException",
             "ErrorMessage": "Rate exceeded for shard in stream telemetry under account 000000000000."}


def fail_pct() -> int:
    try:
        drill = json.loads(aws.client("ssm").get_parameter(Name=DRILL_PARAMETER)["Parameter"]["Value"])
    except Exception:  # noqa: BLE001 - no parameter or not JSON: no drill
        return 0
    if drill.get("until") and time.time() > float(drill["until"]):
        return 0
    return max(0, min(100, int(drill.get("fail_pct", 0))))


def _answer(status: int, body: dict) -> dict:
    return {"statusCode": status, "headers": {"Content-Type": "application/x-amz-json-1.1"}, "body": json.dumps(body)}


def put_records(request: dict) -> dict:
    share = fail_pct()
    records = request.get("Records", [])
    dropped = {i for i in range(len(records)) if share and random.random() * 100 < share}
    forwarded = [i for i in range(len(records)) if i not in dropped]
    entries: list[dict] = [dict(THROTTLED) for _ in records]
    if forwarded:
        arguments = {k: v for k, v in request.items() if k in ("StreamName", "StreamARN")}
        result = aws.client("kinesis", os.environ["AWS_ENDPOINT_URL"]).put_records(Records=[
            {"Data": base64.b64decode(records[i]["Data"]), "PartitionKey": records[i]["PartitionKey"],
             **({"ExplicitHashKey": records[i]["ExplicitHashKey"]} if records[i].get("ExplicitHashKey") else {})}
            for i in forwarded], **arguments)
        for i, entry in zip(forwarded, result["Records"]):
            entries[i] = entry
    return {"FailedRecordCount": sum(1 for entry in entries if "ErrorCode" in entry), "Records": entries}


def put_record(request: dict) -> dict:
    result = aws.client("kinesis", os.environ["AWS_ENDPOINT_URL"]).put_record(
        Data=base64.b64decode(request["Data"]), PartitionKey=request["PartitionKey"],
        **{k: v for k, v in request.items() if k in ("StreamName", "StreamARN", "ExplicitHashKey")})
    return {"ShardId": result["ShardId"], "SequenceNumber": result["SequenceNumber"]}


def handler(event, context):
    headers = {name.lower(): value for name, value in (event.get("headers") or {}).items()}
    operation = headers.get("x-amz-target", "").rsplit(".", 1)[-1]
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode()
    request = json.loads(raw)
    if operation == "PutRecords":
        return _answer(200, put_records(request))
    if operation == "PutRecord":
        return _answer(200, put_record(request))
    return _answer(400, {"__type": "UnsupportedOperationException",
                         "message": f"the drill proxy forwards PutRecords and PutRecord only, not {operation or 'this request'}"})
