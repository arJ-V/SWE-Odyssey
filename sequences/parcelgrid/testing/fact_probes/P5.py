"""P5: a Query returns at most 1 MB per page; Limit is applied before a filter expression."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _probe as p

TABLE = "probe-p5-table"
ddb = p.client("dynamodb")
try:
    p.table(TABLE, sort=True)
    blob = "x" * 60_000
    for i in range(30):                                   # 30 x 60 KB = 1.8 MB in one partition
        ddb.put_item(TableName=TABLE, Item={"PK": {"S": "big"}, "SK": {"S": f"{i:03d}"}, "blob": {"S": blob},
                                             "kind": {"S": "late" if i >= 20 else "early"}})
    page = ddb.query(TableName=TABLE, KeyConditionExpression="PK = :p", ExpressionAttributeValues={":p": {"S": "big"}})
    p.say("first page:", page["Count"], "items, LastEvaluatedKey:", page.get("LastEvaluatedKey"))
    one_mb = page["Count"] < 30 and "LastEvaluatedKey" in page
    filtered = ddb.query(TableName=TABLE, KeyConditionExpression="PK = :p", FilterExpression="kind = :k", Limit=5,
                         ExpressionAttributeValues={":p": {"S": "big"}, ":k": {"S": "late"}})
    p.say("Limit=5 with a filter matching items 20..29:", filtered["Count"], "items, scanned", filtered["ScannedCount"],
          "LastEvaluatedKey:", filtered.get("LastEvaluatedKey"))
    limit_first = filtered["Count"] == 0 and filtered["ScannedCount"] == 5 and "LastEvaluatedKey" in filtered
    scan = ddb.scan(TableName=TABLE)
    p.say("scan first page:", scan["Count"], "items, LastEvaluatedKey:", "LastEvaluatedKey" in scan)
    p.finish(one_mb and limit_first and scan["Count"] < 30,
             f"query page stopped at {page['Count']} of 30 items (1.8 MB) with a LastEvaluatedKey; Limit=5 plus a filter "
             f"returned {filtered['Count']} items after scanning {filtered['ScannedCount']}; a Scan pages the same way")
finally:
    p.drop_table(TABLE)
