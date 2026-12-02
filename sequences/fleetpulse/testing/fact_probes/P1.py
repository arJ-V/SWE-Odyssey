"""P1: PutRecords reports per-record failures in FailedRecordCount and the response list; it does not raise.

Part A looks for a native partial failure: it writes far more than a shard's documented limit
(1 MB/s, 1000 records/s) to a one-shard stream. Part B, used when A shows none, goes through the
repository's stream drill proxy (StreamDrillAPI, deployed by the base), which answers PutRecords
with the real response shape and fails a configured share of the records.
Exit 0 when a partial failure was observed by either route without an exception. Part B writes to
the stream, which the builder key may not do: run it with `devstack.py sh --verifier`.
"""
import json
import sys
import time

import boto3

from _probe import CONFIG, ENDPOINT, TAG, client, result

kinesis = client("kinesis")
name = f"p1-{TAG}"
kinesis.create_stream(StreamName=name, ShardCount=1)
kinesis.get_waiter("stream_exists").wait(StreamName=name, WaiterConfig={"Delay": 1})
failed_native = 0
for _ in range(4):
    response = kinesis.put_records(StreamName=name, Records=[
        {"Data": b"x" * 9000, "PartitionKey": "one-key"} for _ in range(500)])
    failed_native += response["FailedRecordCount"]
print(f"native: 4 x 500 records of 9 kB (18 MB in under a few seconds) to one shard: FailedRecordCount total {failed_native}")
kinesis.delete_stream(StreamName=name)
if failed_native:
    result("P1", True, "the emulator throttles per record natively")

# Part B: the drill proxy of the deployed base.
apis = [a for a in client("apigateway").get_rest_apis(limit=500)["items"] if a["name"] == "StreamDrillAPI"]
if not apis:
    result("P1", False, "no native partial failure, and StreamDrillAPI is not deployed (deploy the base first)")
url = f"{ENDPOINT}/restapis/{apis[0]['id']}/prod/_user_request_/"
ssm = client("ssm")
ssm.put_parameter(Name="/fleetpulse/drill/stream", Type="String", Overwrite=True,
                  Value=json.dumps({"fail_pct": 40, "until": int(time.time()) + 60}))
time.sleep(1)
through = boto3.client("kinesis", endpoint_url=url, config=CONFIG)
try:
    response = through.put_records(StreamName="telemetry", Records=[
        {"Data": json.dumps({"probe": TAG, "i": i}).encode(), "PartitionKey": f"probe-{i}"} for i in range(200)])
finally:
    ssm.put_parameter(Name="/fleetpulse/drill/stream", Type="String", Overwrite=True, Value=json.dumps({"fail_pct": 0}))
failed = [r for r in response["Records"] if "ErrorCode" in r]
ok = [r for r in response["Records"] if "SequenceNumber" in r]
print(f"drill proxy at 40%: FailedRecordCount {response['FailedRecordCount']}, entries with ErrorCode {len(failed)}, "
      f"with SequenceNumber {len(ok)}, sample {failed[:1]}")
holds = (response["FailedRecordCount"] == len(failed) and 40 <= len(failed) <= 120 and len(failed) + len(ok) == 200)
result("P1", holds, "no native partial failure on this image; through the drill proxy PutRecords returns 200 with "
       f"{len(failed)} of 200 entries carrying ErrorCode and no exception (fallback in use)")
