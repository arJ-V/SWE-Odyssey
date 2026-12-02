"""P2: a message that keeps failing blocks the rest of its FIFO message group until it moves to the DLQ.

A Lambda consumes a FIFO queue (redrive: maxReceiveCount 2, visibility 4 s) and reports bodies that
start with "poison" as failed. Sent in order: group A: poison, a-good; group B: b-good. Expected: b-good is
processed at once; a-good only after the poison message has reached the DLQ. A second run checks that
messages of one group are never processed concurrently (handler sleeps; start/end times recorded).

Observed on this image: while the poison message is in flight (invisible) nothing else of its group is
delivered. When it becomes visible again, the next batch can carry the poison message AND the messages
behind it, in order. So the blocking holds end to end only for a consumer that stops at the first
failure of a group inside a batch and reports the rest of that group as failed too (the handler below
does; the ledger's poster does the same). A consumer that keeps going processes a-good in the same
batch as the poison message's second attempt. Messages that were already queued behind the poison
message share its receive attempts, so they can reach the DLQ together with it.
"""

import json
import time

from _probe import client, function, result, tag, wait

t = tag()
sqs, ddb, lam = client("sqs"), client("dynamodb"), client("lambda")
table = f"probe-p2-{t}"
ddb.create_table(TableName=table, KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
                 AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}], BillingMode="PAY_PER_REQUEST")
dlq = sqs.create_queue(QueueName=f"probe-p2-dlq-{t}.fifo", Attributes={"FifoQueue": "true"})["QueueUrl"]
dlq_arn = sqs.get_queue_attributes(QueueUrl=dlq, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
url = sqs.create_queue(QueueName=f"probe-p2-{t}.fifo", Attributes={
    "FifoQueue": "true", "VisibilityTimeout": "4",
    "RedrivePolicy": json.dumps({"deadLetterTargetArn": dlq_arn, "maxReceiveCount": "2"})})["QueueUrl"]
arn = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
SOURCE = '''
import os, time, boto3
ddb = boto3.client("dynamodb", endpoint_url=os.environ["AWS_ENDPOINT_URL"])
def handler(event, context):
    failures, blocked = [], set()
    for record in event["Records"]:
        body = record["body"]
        group = record["attributes"]["MessageGroupId"]
        start = time.time()
        if group in blocked and os.environ.get("STOP_AT_FAILURE") == "1":
            failures.append({"itemIdentifier": record["messageId"]})
            continue
        if body.startswith("poison"):
            blocked.add(group)
            ddb.update_item(TableName=os.environ["TABLE"], Key={"id": {"S": body}},
                            UpdateExpression="ADD attempts :one", ExpressionAttributeValues={":one": {"N": "1"}})
            failures.append({"itemIdentifier": record["messageId"]})
            continue
        if body.startswith("slow"):
            time.sleep(1.0)
        ddb.put_item(TableName=os.environ["TABLE"], Item={"id": {"S": body}, "start": {"N": str(start)},
                                                           "end": {"N": str(time.time())},
                                                           "group": {"S": record["attributes"]["MessageGroupId"]}})
    return {"batchItemFailures": failures}
'''
function(f"probe-p2-{t}", SOURCE, env={"TABLE": table, "STOP_AT_FAILURE": "1"})
lam.create_event_source_mapping(FunctionName=f"probe-p2-{t}", EventSourceArn=arn, BatchSize=10,
                                FunctionResponseTypes=["ReportBatchItemFailures"])


def send(body, group):
    sqs.send_message(QueueUrl=url, MessageBody=body, MessageGroupId=group, MessageDeduplicationId=f"{body}-{tag()}")


def row(body):
    return ddb.get_item(TableName=table, Key={"id": {"S": body}}).get("Item")


def dlq_depth():
    return int(sqs.get_queue_attributes(QueueUrl=dlq, AttributeNames=["ApproximateNumberOfMessages"])
               ["Attributes"]["ApproximateNumberOfMessages"])


started = time.time()
send("poison-1", "A")
send("a-good", "A")
send("b-good", "B")
wait(lambda: row("b-good"), 60, "b-good (other group) to be processed")
b_at = time.time() - started
dlq_at = a_at = None
deadline = time.time() + 60
while time.time() < deadline and dlq_at is None:
    if a_at is None and row("a-good"):
        a_at = time.time() - started
    if dlq_depth():
        dlq_at = time.time() - started
    time.sleep(0.25)
attempts = int(row("poison-1")["attempts"]["N"]) if row("poison-1") else 0
a_before_dlq = a_at is not None and (dlq_at is None or a_at < dlq_at - 0.5)
time.sleep(6)
a_fate = "processed after the poison message left" if row("a-good") else "moved to the DLQ with it"
in_dlq = dlq_depth()
send("a-later", "A")
later_started = time.time()
wait(lambda: row("a-later"), 30, "a message sent to group A after the poison message left")
later_took = time.time() - later_started
blocked = dlq_at is not None and attempts == 2 and not a_before_dlq and later_took < 10

# serialization inside one group
for i in range(5):
    send(f"slow-{i}", "S")
wait(lambda: all(row(f"slow-{i}") for i in range(5)), 90, "five slow messages of one group")
spans = sorted((float(row(f"slow-{i}")["start"]["N"]), float(row(f"slow-{i}")["end"]["N"]), i) for i in range(5))
overlap = any(spans[k + 1][0] < spans[k][1] - 0.05 for k in range(4))
in_order = [s[2] for s in spans] == list(range(5))
observed = (f"b-good (group B) processed after {b_at:.1f}s; poison message of group A: {attempts} attempts, in the DLQ after "
            f"{dlq_at:.1f}s; a-good (queued behind it in group A) was not processed before that and was {a_fate} "
            f"(DLQ depth {in_dlq}); a message sent to group A afterwards was processed in {later_took:.1f}s; "
            f"five slow messages of one group: overlap={overlap}, in order={in_order}")
result(blocked and not overlap and in_order, observed)
