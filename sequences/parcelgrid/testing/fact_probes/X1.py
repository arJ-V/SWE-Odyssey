"""X1 (design probe, not a ledger fact): how DynamoDB stream records reach a Lambda on this image.

- the two records of one TransactWriteItems (a delete and an update) arrive in the same batch;
- how long after create_event_source_mapping(LATEST) returns a write is first seen;
- the delay from a write to the invocation.
"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _probe as p

TABLE, FN, LOG = "probe-x1-table", "probe-x1-fn", "probe-x1-log"
ddb, lam = p.client("dynamodb"), p.client("lambda")
try:
    desc = p.table(TABLE, stream=True)
    p.table(LOG)
    p.function(FN, p.LOGGER, {"LOG_TABLE": LOG})
    uuid = lam.create_event_source_mapping(FunctionName=FN, EventSourceArn=desc["LatestStreamArn"],
                                           StartingPosition="LATEST", BatchSize=100)["UUID"]
    start = time.monotonic()
    marks = []
    for i in range(16):                      # a write every 0.5 s for 8 s after the mapping was created
        ddb.put_item(TableName=TABLE, Item={"PK": {"S": f"w-{i:02d}"}})
        marks.append(round(time.monotonic() - start, 2))
        time.sleep(0.5)
    time.sleep(6)
    seen = sorted({i for batch in p.invocations(LOG) for i in batch})
    first = next((n for n in range(16) if f"INSERT:w-{n:02d}" in seen), None)
    p.say("writes at", marks)
    p.say("first write seen by the LATEST mapping:", first, "at", marks[first] if first is not None else None, "s; seen:", len(seen))
    same, total = 0, 12
    for n in range(total):
        ddb.put_item(TableName=TABLE, Item={"PK": {"S": f"a-{n}"}, "v": {"S": "old"}})
        ddb.put_item(TableName=TABLE, Item={"PK": {"S": f"b-{n}"}, "v": {"S": "old"}})
    time.sleep(5)
    for n in range(total):
        ddb.transact_write_items(TransactItems=[
            {"Delete": {"TableName": TABLE, "Key": {"PK": {"S": f"a-{n}"}}}},
            {"Update": {"TableName": TABLE, "Key": {"PK": {"S": f"b-{n}"}}, "UpdateExpression": "SET v = :v",
                        "ExpressionAttributeValues": {":v": {"S": "new"}}}}])
        time.sleep(0.37)
    p.wait(lambda: any(f"MODIFY:b-{total - 1}" in b for b in p.invocations(LOG)), 30)
    time.sleep(2)
    batches = p.invocations(LOG)
    for n in range(total):
        same += any(f"REMOVE:a-{n}" in b and f"MODIFY:b-{n}" in b for b in batches)
    p.say(f"transactions whose delete and update arrived in one batch: {same} of {total}")
    removes = [r for e in p.raw_events(LOG) for r in e["Records"] if r["eventName"] == "REMOVE"]
    p.say("a REMOVE record:", json.dumps(removes[0])[:600])
    p.finish(same == total and first is not None, f"co-batched {same}/{total}; first write seen {marks[first] if first is not None else None}s after create")
finally:
    p.drop_function(FN)
    p.drop_table(LOG)
    p.drop_table(TABLE)
