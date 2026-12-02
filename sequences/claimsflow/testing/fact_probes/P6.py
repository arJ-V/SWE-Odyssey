"""P6: a message being processed longer than the visibility timeout is delivered again.

Shown twice: with plain receives, and with a Lambda event source mapping whose function runs longer
than the queue's visibility timeout (how many invocations, and do they overlap)."""
import json
import time

from _probe import Report, SUFFIX, client, function

r = Report("P6")
sqs, lam, ddb = client("sqs"), client("lambda"), client("dynamodb")
url = sqs.create_queue(QueueName=f"p6-plain-{SUFFIX}.fifo", Attributes={
    "FifoQueue": "true", "ContentBasedDeduplication": "true", "VisibilityTimeout": "2"})["QueueUrl"]
sqs.send_message(QueueUrl=url, MessageBody="slow", MessageGroupId="g")
first = sqs.receive_message(QueueUrl=url, WaitTimeSeconds=2, AttributeNames=["All"]).get("Messages", [])
again_early = sqs.receive_message(QueueUrl=url, WaitTimeSeconds=0).get("Messages", [])
time.sleep(3)
second = sqs.receive_message(QueueUrl=url, WaitTimeSeconds=2, AttributeNames=["All"]).get("Messages", [])
r.check(first and not again_early and second and second[0]["Attributes"]["ApproximateReceiveCount"] == "2",
        f"plain receives: invisible for the timeout, then delivered again (receive count "
        f"{second[0]['Attributes']['ApproximateReceiveCount'] if second else None})")

table = f"p6-log-{SUFFIX}"
ddb.create_table(TableName=table, KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
                 AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}], BillingMode="PAY_PER_REQUEST")
name = f"p6-slow-{SUFFIX}"
function(name, """
import boto3, os, time, uuid
ddb = boto3.client("dynamodb", endpoint_url=os.environ["AWS_ENDPOINT_URL"])
def handler(event, context):
    for record in event["Records"]:
        start = time.time()
        time.sleep(float(os.environ["SLEEP"]))
        ddb.put_item(TableName=os.environ["TABLE"], Item={"id": {"S": uuid.uuid4().hex}, "body": {"S": record["body"]},
                     "start": {"N": str(start)}, "end": {"N": str(time.time())},
                     "count": {"S": record["attributes"]["ApproximateReceiveCount"]}})
""", timeout=30, env={"TABLE": table, "SLEEP": "7"})
qurl = sqs.create_queue(QueueName=f"p6-esm-{SUFFIX}.fifo", Attributes={
    "FifoQueue": "true", "ContentBasedDeduplication": "true", "VisibilityTimeout": "3"})["QueueUrl"]
qarn = sqs.get_queue_attributes(QueueUrl=qurl, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
lam.create_event_source_mapping(FunctionName=name, EventSourceArn=qarn, BatchSize=1)
time.sleep(3)
sqs.send_message(QueueUrl=qurl, MessageBody="payout-1", MessageGroupId="pol-1")
time.sleep(32)
rows = sorted(ddb.scan(TableName=table)["Items"], key=lambda i: float(i["start"]["N"]))
spans = [(round(float(i["start"]["N"]) - float(rows[0]["start"]["N"]), 1), round(float(i["end"]["N"]) - float(rows[0]["start"]["N"]), 1),
          i["count"]["S"]) for i in rows]
overlap = any(spans[k + 1][0] < spans[k][1] for k in range(len(spans) - 1))
r.check(len(rows) >= 2, f"event source mapping, function 7s, visibility 3s: {len(rows)} invocations for one message; "
                        f"(start, end, receive count) = {spans}")
r.note(f"invocations overlap in time: {overlap}")
left = sqs.get_queue_attributes(QueueUrl=qurl, AttributeNames=["All"])["Attributes"]
r.note(f"queue afterwards: visible={left['ApproximateNumberOfMessages']} in flight={left['ApproximateNumberOfMessagesNotVisible']}")
for m in lam.list_event_source_mappings(FunctionName=name)["EventSourceMappings"]:
    lam.delete_event_source_mapping(UUID=m["UUID"])
lam.delete_function(FunctionName=name)
r.done()
