"""X1 (found while building TF-02, not in the design's list): what a disabled mapping does with messages
that arrive soon after it was disabled, and in which order they are delivered once it is enabled again."""
from _probe import *

sqs, lam, ddb = client("sqs"), client("lambda"), client("dynamodb")
table = f"probe-x1-{TAG}"
ddb.create_table(TableName=table, KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}],
                 AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}], BillingMode="PAY_PER_REQUEST")
SOURCE = '''
import boto3, os
ddb = boto3.client("dynamodb", endpoint_url=os.environ["AWS_ENDPOINT_URL"])
def handler(event, context):
    for r in event["Records"]:
        n = ddb.update_item(TableName=os.environ["TABLE"], Key={"pk": {"S": "counter"}}, UpdateExpression="ADD n :one",
                            ExpressionAttributeValues={":one": {"N": "1"}}, ReturnValues="UPDATED_NEW")["Attributes"]["n"]["N"]
        ddb.put_item(TableName=os.environ["TABLE"], Item={"pk": {"S": r["body"]}, "seq": {"N": n}})
'''
fn = f"probe-x1-{TAG}"
function(fn, SOURCE, env={"TABLE": table})
url = sqs.create_queue(QueueName=f"probe-x1-{TAG}", Attributes={"VisibilityTimeout": "20"})["QueueUrl"]
arn = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
uuid_ = lam.create_event_source_mapping(FunctionName=fn, EventSourceArn=arn, BatchSize=10)["UUID"]
wait(lambda: lam.get_event_source_mapping(UUID=uuid_)["State"] == "Enabled", 60, "mapping Enabled")
seen = lambda body: ddb.get_item(TableName=table, Key={"pk": {"S": body}}).get("Item")
depth = lambda: tuple(int(v) for v in sqs.get_queue_attributes(QueueUrl=url, AttributeNames=[
    "ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"])["Attributes"].values())
sqs.send_message(QueueUrl=url, MessageBody="warm")
wait(lambda: seen("warm"), 60, "the first delivery")
time.sleep(float(sys.argv[1]) if len(sys.argv) > 1 else 3)
lam.update_event_source_mapping(UUID=uuid_, Enabled=False)
wait(lambda: lam.get_event_source_mapping(UUID=uuid_)["State"] == "Disabled", 60, "mapping Disabled")
time.sleep(float(sys.argv[2]) if len(sys.argv) > 2 else 4)
for i in range(5):
    sqs.send_message(QueueUrl=url, MessageBody=f"held-{i}")
    time.sleep(0.2)
time.sleep(3)
print("depth (waiting, in flight) 3 s after sending 5 to the disabled mapping:", depth(), "delivered:", [i for i in range(5) if seen(f"held-{i}")])
mode = sys.argv[3] if len(sys.argv) > 3 else "wait"
if mode == "wait":
    start = time.time()
    wait(lambda: depth()[1] == 0, 60, "in-flight messages to return")
    print(f"in flight back to 0 after {time.time() - start:.0f}s; depth {depth()}")
lam.update_event_source_mapping(UUID=uuid_, Enabled=True)
wait(lambda: all(seen(f"held-{i}") for i in range(5)), 90, "the held messages")
print("order after enabling:", [int(seen(f"held-{i}")["seq"]["N"]) for i in range(5)])
