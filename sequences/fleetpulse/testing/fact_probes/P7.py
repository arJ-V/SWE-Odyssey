"""P7: a Kinesis-triggered Lambda retries a failed batch, so records are seen again."""
import json
import time

from _probe import TAG, client, make_function, result, wait

kinesis, lam, ddb = client("kinesis"), client("lambda"), client("dynamodb")
name = f"p7-{TAG}"
kinesis.create_stream(StreamName=name, ShardCount=1)
kinesis.get_waiter("stream_exists").wait(StreamName=name, WaiterConfig={"Delay": 1})
arn = kinesis.describe_stream_summary(StreamName=name)["StreamDescriptionSummary"]["StreamARN"]
ddb.create_table(TableName=name, KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}],
                 AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}], BillingMode="PAY_PER_REQUEST")
ddb.get_waiter("table_exists").wait(TableName=name, WaiterConfig={"Delay": 1})
SOURCE = '''
import base64, json, os, boto3
ddb = boto3.client("dynamodb", endpoint_url=os.environ["AWS_ENDPOINT_URL"])
def handler(event, context):
    table = os.environ["TABLE"]
    for record in event["Records"]:
        body = json.loads(base64.b64decode(record["kinesis"]["data"]))
        ddb.update_item(TableName=table, Key={"pk": {"S": body["id"]}}, UpdateExpression="ADD seen :one SET seq = :s",
                        ExpressionAttributeValues={":one": {"N": "1"}, ":s": {"S": record["kinesis"]["sequenceNumber"]}})
    calls = ddb.update_item(TableName=table, Key={"pk": {"S": "calls"}}, UpdateExpression="ADD seen :one",
                            ExpressionAttributeValues={":one": {"N": "1"}}, ReturnValues="UPDATED_NEW")
    if int(calls["Attributes"]["seen"]["N"]) <= 2:
        raise RuntimeError("fail after applying the whole batch (first two invocations)")
    return {"ok": True}
'''
make_function(name, SOURCE, env={"TABLE": name})
lam.create_event_source_mapping(FunctionName=name, EventSourceArn=arn, StartingPosition="TRIM_HORIZON", BatchSize=10,
                                MaximumBatchingWindowInSeconds=1)
time.sleep(3)
kinesis.put_records(StreamName=name, Records=[
    {"Data": json.dumps({"id": f"r{i}"}).encode(), "PartitionKey": "k"} for i in range(3)])
start = time.time()


def counts():
    items = ddb.scan(TableName=name, ConsistentRead=True)["Items"]
    return {i["pk"]["S"]: int(i["seen"]["N"]) for i in items}


seen = wait(lambda: (lambda c: c if c.get("calls", 0) >= 3 else None)(counts()), 120, 2) or counts()
seconds = time.time() - start
time.sleep(6)
final = counts()
for mapping in lam.list_event_source_mappings(FunctionName=name)["EventSourceMappings"]:
    lam.delete_event_source_mapping(UUID=mapping["UUID"])
holds = final.get("calls") == 3 and all(final.get(f"r{i}") == 3 for i in range(3))
result("P7", holds, f"a handler that raised on its first two invocations was invoked {final.get('calls')} times with "
       f"the same 3 records; each record was applied {[final.get(f'r{i}') for i in range(3)]} times "
       f"(third invocation {seconds:.0f}s after the write); no further invocation after success")
