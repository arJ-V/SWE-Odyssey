"""P6: sort keys compare as strings; unpadded numbers and mixed timestamp formats do not sort by time."""
from _probe import resource, table, uid, verdict

name = f"probe-p6-{uid()}"
table(name, sort="sk")
t = resource("dynamodb").Table(name)
# (sort key, the instant it stands for in epoch seconds)
rows = [("us#999999999", 999999999), ("us#1700000000", 1700000000), ("us#2023-11-14T22:13:20Z", 1700000000 - 0),
        ("us#1790000000", 1790000000), ("us#2024-06-01T00:00:00Z", 1717200000), ("us#86400", 86400)]
for sk, instant in rows:
    t.put_item(Item={"pk": "sku", "sk": sk, "instant": instant})
got = t.query(KeyConditionExpression="pk = :p AND begins_with(sk, :r)", ExpressionAttributeValues={":p": "sku", ":r": "us#"})["Items"]
by_key = [(i["sk"], int(i["instant"])) for i in got]
last_by_key = by_key[-1]
truly_latest = max(rows, key=lambda r: r[1])
print("order returned:", [k for k, _ in by_key])
in_time_order = [i for _, i in by_key] == sorted(i for _, i in by_key)
padded = sorted(f"us#{i * 1000:015d}" for _, i in rows) == [f"us#{i * 1000:015d}" for i in sorted(i for _, i in rows)]
verdict("P6", not in_time_order and last_by_key != truly_latest and padded,
        f"key order is not time order; the last key is {last_by_key[0]} while the latest instant is {truly_latest[0]}; "
        f"zero-padded epoch milliseconds sort by time: {padded}")
