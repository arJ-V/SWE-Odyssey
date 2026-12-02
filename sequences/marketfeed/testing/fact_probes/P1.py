"""P1: BatchWriteItem takes at most 25 items and returns UnprocessedItems instead of raising when
it cannot write some.

The 25-item limit is shown directly. The second half cannot be provoked on the emulator (it never
throttles), so the probe also shows the fallback: with a fault drill active, the client factory's
hooks (common/faults.py) withhold part of a batch and hand it back in UnprocessedItems, without
raising, and answer write attempts with ProvisionedThroughputExceededException.
"""
import sys

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from _probe import ENDPOINT, client, resource, table, uid, verdict

sys.path.insert(0, "/app")
ddb = client("dynamodb")
name = f"probe-p1-{uid()}"
table(name)
res = resource("dynamodb")
limit_error = None
try:
    res.batch_write_item(RequestItems={name: [{"PutRequest": {"Item": {"pk": f"k{i}"}}} for i in range(26)]})
except ClientError as exc:
    limit_error = exc.response["Error"]["Code"]
natural = 0
for batch in range(40):
    answer = res.batch_write_item(RequestItems={name: [{"PutRequest": {"Item": {"pk": f"b{batch}-{i}", "pad": "x" * 2000}}}
                                                       for i in range(25)]})
    natural += sum(len(v) for v in answer.get("UnprocessedItems", {}).values())
print(f"26 items -> {limit_error}; 40 full batches on the emulator returned {natural} unprocessed items")

from common import faults  # noqa: E402 - the repository's fault drill hooks
faults.TABLE = f"probe-p1-settings-{uid()}"
ddb.create_table(TableName=faults.TABLE, AttributeDefinitions=[{"AttributeName": "name", "AttributeType": "S"}],
                 KeySchema=[{"AttributeName": "name", "KeyType": "HASH"}], BillingMode="PAY_PER_REQUEST")
drilled = boto3.resource("dynamodb", endpoint_url=ENDPOINT, region_name="us-east-1",
                         config=Config(retries={"max_attempts": 0, "mode": "legacy"}))
faults.attach(drilled.meta.client)
faults.start(unprocessed_rate=1.0, tables=[name], client=ddb)
faults._state["read_at"] = 0
answer = drilled.batch_write_item(RequestItems={name: [{"PutRequest": {"Item": {"pk": f"d{i}"}}} for i in range(25)]})
handed_back = len(answer.get("UnprocessedItems", {}).get(name, []))
written = sum(page["Count"] for page in ddb.get_paginator("scan").paginate(
    TableName=name, Select="COUNT", FilterExpression="begins_with(pk, :p)", ExpressionAttributeValues={":p": {"S": "d"}}))
faults.start(throttle_rate=1.0, tables=[name], client=ddb)
faults._state["read_at"] = 0
throttle = None
try:
    drilled.Table(name).put_item(Item={"pk": "t"})
except ClientError as exc:
    throttle = exc.response["Error"]["Code"]
faults.stop(client=ddb)
print(f"drill: 25 requests -> {handed_back} handed back in UnprocessedItems, {written} written, no exception; "
      f"a throttled put raises {throttle}")
fallback_ok = handed_back >= 1 and handed_back + written == 25 and throttle == "ProvisionedThroughputExceededException"
if limit_error != "ValidationException":
    verdict("P1", False, f"a 26-item batch was answered with {limit_error}")
verdict("P1", natural > 0,
        f"the 25-item limit is enforced (26 items -> {limit_error}), but 40 full batches returned {natural} unprocessed items: "
        "the emulator never hands items back or throttles",
        fallback=(f"under a fault drill the client factory's hooks handed back {handed_back} of 25 requests in UnprocessedItems "
                  f"without raising ({written} written) and a throttled put raised {throttle}") if fallback_ok else None)
