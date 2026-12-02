"""P9: a scan or query returns at most 1 MB per page."""
from _probe import resource, table, uid, verdict

name = f"probe-p9-{uid()}"
table(name, sort="sk")
t = resource("dynamodb").Table(name)
with t.batch_writer() as writer:
    for i in range(600):
        writer.put_item(Item={"pk": "one" if i % 2 else f"p{i:05d}", "sk": f"{i:05d}", "pad": "x" * 7000})
scan = t.scan()
query = t.query(KeyConditionExpression="pk = :p", ExpressionAttributeValues={":p": "one"})
pages, key = 1, scan.get("LastEvaluatedKey")
total = scan["Count"]
while key:
    page = t.scan(ExclusiveStartKey=key)
    pages, key, total = pages + 1, page.get("LastEvaluatedKey"), total + page["Count"]
print(f"600 items of ~7 KB: first scan page {scan['Count']} items, {pages} pages, {total} in all; "
      f"first query page {query['Count']} of 300, LastEvaluatedKey present: {'LastEvaluatedKey' in query}")
verdict("P9", scan["Count"] < 600 and "LastEvaluatedKey" in scan and total == 600 and query["Count"] < 300
        and "LastEvaluatedKey" in query,
        f"the first scan page stopped at {scan['Count']} items and the first query page at {query['Count']}, each with a LastEvaluatedKey")
