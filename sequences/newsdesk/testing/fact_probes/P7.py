"""P7: Limit on a query is applied before the filter expression."""
from _probe import TAG, client, finish

ddb = client("dynamodb")
table = f"probe-p7-{TAG}"
ddb.create_table(TableName=table, KeySchema=[{"AttributeName": "section", "KeyType": "HASH"}, {"AttributeName": "published_at", "KeyType": "RANGE"}],
                 AttributeDefinitions=[{"AttributeName": n, "AttributeType": "S"} for n in ("section", "published_at")],
                 BillingMode="PAY_PER_REQUEST")
for i in range(30):
    ddb.put_item(TableName=table, Item={"section": {"S": "world"}, "published_at": {"S": f"2026-01-{i + 1:02d}"},
                                        "status": {"S": "published" if i % 3 else "unpublished"}})
page = ddb.query(TableName=table, KeyConditionExpression="#s = :s", FilterExpression="#st = :live", Limit=20, ScanIndexForward=False,
                 ExpressionAttributeNames={"#s": "section", "#st": "status"},
                 ExpressionAttributeValues={":s": {"S": "world"}, ":live": {"S": "published"}})
ddb.delete_table(TableName=table)
finish("P7", page["ScannedCount"] == 20 and page["Count"] < 20 and "LastEvaluatedKey" in page,
       f"Limit=20 with a filter read {page['ScannedCount']} items and returned {page['Count']} (20 matching items exist); "
       f"LastEvaluatedKey present: {'LastEvaluatedKey' in page}")
