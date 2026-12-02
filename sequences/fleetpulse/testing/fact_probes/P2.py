"""P2: TTL deletion is not immediate; expired items can still be read."""
import time

from _probe import TAG, client, result

ddb = client("dynamodb")
name = f"p2-{TAG}"
ddb.create_table(TableName=name, KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}],
                 AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}], BillingMode="PAY_PER_REQUEST")
ddb.get_waiter("table_exists").wait(TableName=name, WaiterConfig={"Delay": 1})
ddb.update_time_to_live(TableName=name, TimeToLiveSpecification={"Enabled": True, "AttributeName": "expires_at"})
ddb.put_item(TableName=name, Item={"pk": {"S": "old"}, "expires_at": {"N": str(int(time.time()) - 3600)}})
seen = []
for _ in range(4):
    time.sleep(5)
    seen.append("Item" in ddb.get_item(TableName=name, Key={"pk": {"S": "old"}}))
status = ddb.describe_time_to_live(TableName=name)["TimeToLiveDescription"]["TimeToLiveStatus"]
ddb.delete_table(TableName=name)
result("P2", all(seen), f"TTL {status}; an item that expired an hour ago was still returned by GetItem at 5, 10, 15, 20 s: {seen}")
