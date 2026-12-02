"""P3: a GSI read is eventually consistent and cannot enforce uniqueness."""
from botocore.exceptions import ClientError
from _probe import TAG, client, finish

ddb = client("dynamodb")
table = f"probe-p3-{TAG}"
ddb.create_table(TableName=table, KeySchema=[{"AttributeName": "article_id", "KeyType": "HASH"}],
                 AttributeDefinitions=[{"AttributeName": n, "AttributeType": "S"} for n in ("article_id", "slug")],
                 BillingMode="PAY_PER_REQUEST",
                 GlobalSecondaryIndexes=[{"IndexName": "by-slug", "KeySchema": [{"AttributeName": "slug", "KeyType": "HASH"}],
                                          "Projection": {"ProjectionType": "ALL"}}])
for article in ("a1", "a2"):   # two base-table items with the same index key: nothing refuses the second
    ddb.put_item(TableName=table, Item={"article_id": {"S": article}, "slug": {"S": "same-slug"}})
count = ddb.query(TableName=table, IndexName="by-slug", KeyConditionExpression="slug = :s",
                  ExpressionAttributeValues={":s": {"S": "same-slug"}})["Count"]
try:
    ddb.query(TableName=table, IndexName="by-slug", KeyConditionExpression="slug = :s",
              ExpressionAttributeValues={":s": {"S": "same-slug"}}, ConsistentRead=True)
    strong = "accepted"
except ClientError as exc:
    strong = exc.response["Error"]["Code"]
ddb.delete_table(TableName=table)
finish("P3", count == 2 and strong == "ValidationException",
       f"two items with one index key both stored (index query returns {count}); ConsistentRead on the index: {strong}. "
       "On this emulator an index read right after a write already sees it, so a query-then-write check only "
       "fails under concurrency")
