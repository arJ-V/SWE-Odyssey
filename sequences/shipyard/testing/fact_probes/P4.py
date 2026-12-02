"""P4: TTL deletion is lazy; an expired lock item can still be present."""
import sys
sys.path.insert(0, __import__("os").path.dirname(__file__))
from _probe import *

ddb = client("dynamodb")
table = f"probe-p4-{suffix()}"
ddb.create_table(TableName=table, KeySchema=[{"AttributeName": "service", "KeyType": "HASH"}],
                 AttributeDefinitions=[{"AttributeName": "service", "AttributeType": "S"}], BillingMode="PAY_PER_REQUEST")
ddb.get_waiter("table_exists").wait(TableName=table)
ddb.update_time_to_live(TableName=table, TimeToLiveSpecification={"Enabled": True, "AttributeName": "expires_at"})
ddb.put_item(TableName=table, Item={"service": {"S": "svc"}, "expires_at": {"N": str(int(time.time()) - 60)}})
time.sleep(20)
item = ddb.get_item(TableName=table, Key={"service": {"S": "svc"}}, ConsistentRead=True).get("Item")
try:
    ddb.put_item(TableName=table, Item={"service": {"S": "svc"}, "owner": {"S": "b"}},
                 ConditionExpression="attribute_not_exists(service)")
    blocked = False
except ClientError as exc:
    blocked = exc.response["Error"]["Code"] == "ConditionalCheckFailedException"
ddb.delete_table(TableName=table)
print(f"item whose TTL passed 80 s ago is still returned: {item is not None}; "
      f"attribute_not_exists put is refused: {blocked}")
verdict(item is not None and blocked, "an expired item stays readable and still blocks a conditional put")
