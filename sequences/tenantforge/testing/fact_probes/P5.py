"""P5: creating a second event source mapping for the same queue and function fails; a mapping can be
disabled without deleting it (and a disabled mapping delivers nothing; re-enabled, it delivers what waited,
in the order sent)."""
from _probe import *

sqs, lam, ddb = client("sqs"), client("lambda"), client("dynamodb")
table = f"probe-p5-{TAG}"
ddb.create_table(TableName=table, KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}],
                 AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}], BillingMode="PAY_PER_REQUEST")
SOURCE = '''
import boto3, json, os, time
ddb = boto3.client("dynamodb", endpoint_url=os.environ["AWS_ENDPOINT_URL"])
def handler(event, context):
    for r in event["Records"]:
        n = ddb.update_item(TableName=os.environ["TABLE"], Key={"pk": {"S": "counter"}}, UpdateExpression="ADD n :one",
                            ExpressionAttributeValues={":one": {"N": "1"}}, ReturnValues="UPDATED_NEW")["Attributes"]["n"]["N"]
        ddb.put_item(TableName=os.environ["TABLE"], Item={"pk": {"S": r["body"]}, "seq": {"N": n}})
'''
fn = f"probe-p5-{TAG}"
function(fn, SOURCE, env={"TABLE": table})
url = sqs.create_queue(QueueName=f"probe-p5-{TAG}", Attributes={"VisibilityTimeout": "30"})["QueueUrl"]
arn = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
uuid_ = lam.create_event_source_mapping(FunctionName=fn, EventSourceArn=arn, BatchSize=10)["UUID"]
notes = []
try:
    lam.create_event_source_mapping(FunctionName=fn, EventSourceArn=arn, BatchSize=10)
    fails("P5", "a second mapping for the same queue and function was created")
except ClientError as exc:
    notes.append(f"second mapping -> {code(exc)}")
wait(lambda: lam.get_event_source_mapping(UUID=uuid_)["State"] == "Enabled", 60, "mapping Enabled")


def seen(body):
    return ddb.get_item(TableName=table, Key={"pk": {"S": body}}).get("Item")


sqs.send_message(QueueUrl=url, MessageBody="warm")
wait(lambda: seen("warm"), 60, "the first delivery")
lam.update_event_source_mapping(UUID=uuid_, Enabled=False)
state = wait(lambda: lam.get_event_source_mapping(UUID=uuid_)["State"] in ("Disabled",) and "Disabled", 60, "mapping Disabled")
notes.append(f"update Enabled=False -> State {state}, same UUID")
for i in range(15):
    sqs.send_message(QueueUrl=url, MessageBody=f"held-{i:02d}")
time.sleep(12)
if any(seen(f"held-{i:02d}") for i in range(15)):
    fails("P5", "a disabled mapping still delivered messages")
depth = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["ApproximateNumberOfMessages"])["Attributes"]
notes.append(f"15 messages sent while disabled: none delivered in 12 s, queue depth {depth['ApproximateNumberOfMessages']}")
lam.update_event_source_mapping(UUID=uuid_, Enabled=True)
start = time.time()
wait(lambda: all(seen(f"held-{i:02d}") for i in range(15)), 90, "the held messages after re-enabling")
order = [int(seen(f"held-{i:02d}")["seq"]["N"]) for i in range(15)]
notes.append(f"re-enabled -> all 15 delivered in {time.time() - start:.0f}s; processing order by send order: {order}")
if order != sorted(order):
    notes.append("ORDER NOT PRESERVED")
holds("P5", "; ".join(notes))
