"""P7: stream records for one item arrive in order, but a failed batch is retried and its records
are seen again."""
import time

from _probe import client, function, resource, table, uid, verdict

src = f"probe-p7-{uid()}"
log = f"probe-p7-log-{uid()}"
description = table(src, stream=True)
table(log, sort="sk")
handler = '''
import os, time, boto3
def handler(event, context):
    res = boto3.resource("dynamodb", endpoint_url=os.environ["AWS_ENDPOINT_URL"])
    log = res.Table(os.environ["LOG"])
    fail = False
    for i, record in enumerate(event["Records"]):
        new = record["dynamodb"].get("NewImage") or {}
        log.put_item(Item={"pk": record["dynamodb"]["Keys"]["pk"]["S"], "sk": f"{time.time():.6f}-{i:04d}",
                           "seq": record["dynamodb"]["SequenceNumber"], "v": new.get("v", {}).get("N", "-"),
                           "request": context.aws_request_id})
        if new.get("poison", {}).get("BOOL"):
            flag = log.get_item(Key={"pk": "failed-once", "sk": "x"}).get("Item")
            if not flag:
                log.put_item(Item={"pk": "failed-once", "sk": "x"})
                fail = True
    if fail:
        raise RuntimeError("probe: fail this batch once")
    return {"ok": len(event["Records"])}
'''
name = f"probe-p7-{uid()}"
function(name, {"handler.py": handler}, env={"LOG": log})
lam = client("lambda")
lam.create_event_source_mapping(FunctionName=name, EventSourceArn=description["LatestStreamArn"],
                                StartingPosition="TRIM_HORIZON", BatchSize=100)
t = resource("dynamodb").Table(src)
for v in range(1, 21):
    t.put_item(Item={"pk": "item-a", "v": v})
t.put_item(Item={"pk": "item-b", "v": 1, "poison": True})
for v in range(21, 31):
    t.put_item(Item={"pk": "item-a", "v": v})
rows = []
deadline = time.time() + 120
start = time.time()
while time.time() < deadline:
    rows = resource("dynamodb").Table(log).query(KeyConditionExpression="pk = :p", ExpressionAttributeValues={":p": "item-a"})["Items"]
    seen = [int(r["v"]) for r in rows]
    if seen.count(30) >= 2:
        break
    time.sleep(2)
seen = [int(r["v"]) for r in rows]
first_pass = []
for v in seen:
    if first_pass and v <= first_pass[-1]:
        break
    first_pass.append(v)
repeats = len(seen) - len(set(seen))
requests_ = len({r["request"] for r in rows})
print(f"item-a versions as delivered ({len(seen)} deliveries, {requests_} invocations, {time.time() - start:.0f}s): {seen}")
ordered_each_time = all(a < b for a, b in zip(first_pass, first_pass[1:]))
lam.delete_function(FunctionName=name)
verdict("P7", ordered_each_time and repeats > 0 and sorted(set(seen)) == list(range(1, 31)),
        f"every version of the item was delivered in order; after one failed batch {repeats} records were delivered again")
