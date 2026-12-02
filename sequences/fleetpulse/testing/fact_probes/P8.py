"""P8: DynamoDB ADD is atomic but not idempotent; conditional updates are needed for min, max and once-only application."""
from concurrent.futures import ThreadPoolExecutor

from botocore.exceptions import ClientError

from _probe import TAG, client, result

ddb = client("dynamodb")
name = f"p8-{TAG}"
ddb.create_table(TableName=name, KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}],
                 AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}], BillingMode="PAY_PER_REQUEST")
ddb.get_waiter("table_exists").wait(TableName=name, WaiterConfig={"Delay": 1})
key = {"pk": {"S": "a"}}


def add(_):
    ddb.update_item(TableName=name, Key=key, UpdateExpression="ADD amount :v, n :one",
                    ExpressionAttributeValues={":v": {"N": "5"}, ":one": {"N": "1"}})


with ThreadPoolExecutor(8) as pool:
    list(pool.map(add, range(40)))                      # atomic: 40 concurrent ADDs all count
item = ddb.get_item(TableName=name, Key=key, ConsistentRead=True)["Item"]
atomic = item["amount"]["N"] == "200" and item["n"]["N"] == "40"
add(0)                                                   # the same record applied again counts again
again = ddb.get_item(TableName=name, Key=key, ConsistentRead=True)["Item"]["amount"]["N"]


def once(seq):
    try:
        ddb.update_item(TableName=name, Key={"pk": {"S": "b"}}, UpdateExpression="ADD amount :v SET hw = :s",
                        ConditionExpression="attribute_not_exists(hw) OR hw < :s",
                        ExpressionAttributeValues={":v": {"N": "5"}, ":s": {"S": seq}})
        return True
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        return False


applied = [once("0001"), once("0001"), once("0002"), once("0001")]
total_b = ddb.get_item(TableName=name, Key={"pk": {"S": "b"}}, ConsistentRead=True)["Item"]["amount"]["N"]
ddb.delete_table(TableName=name)
result("P8", atomic and again == "205" and applied == [True, False, True, False] and total_b == "10",
       f"40 concurrent ADD 5 -> total {item['amount']['N']}, n {item['n']['N']}; one repeat -> {again}; "
       f"conditional on a high-water mark: applied {applied}, total {total_b}")
