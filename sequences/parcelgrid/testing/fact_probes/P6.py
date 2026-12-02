"""P6: items lacking the index key attributes are absent from a GSI."""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _probe as p

TABLE = "probe-p6-table"
ddb = p.client("dynamodb")
try:
    p.table(TABLE, sort=True, gsi=True)
    ddb.put_item(TableName=TABLE, Item={"PK": {"S": "a"}, "SK": {"S": "STATE"}, "GSI1PK": {"S": "ROUTE#1"}, "GSI1SK": {"S": "1"}})
    ddb.put_item(TableName=TABLE, Item={"PK": {"S": "b"}, "SK": {"S": "STATE"}})
    ddb.put_item(TableName=TABLE, Item={"PK": {"S": "c"}, "SK": {"S": "STATE"}, "GSI1PK": {"S": "ROUTE#1"}})   # no sort key
    def index():
        return sorted(i["PK"]["S"] for i in ddb.query(TableName=TABLE, IndexName="GSI1", KeyConditionExpression="GSI1PK = :r",
                                                      ExpressionAttributeValues={":r": {"S": "ROUTE#1"}})["Items"])
    first = index()
    ddb.update_item(TableName=TABLE, Key={"PK": {"S": "a"}, "SK": {"S": "STATE"}}, UpdateExpression="REMOVE GSI1PK, GSI1SK")
    ddb.update_item(TableName=TABLE, Key={"PK": {"S": "b"}, "SK": {"S": "STATE"}}, UpdateExpression="SET GSI1PK = :r, GSI1SK = :s",
                    ExpressionAttributeValues={":r": {"S": "ROUTE#1"}, ":s": {"S": "2"}})
    time.sleep(1)
    second = index()
    total = ddb.scan(TableName=TABLE, IndexName="GSI1")["Count"]
    p.say("index before:", first, "after removing the attributes from a and adding them to b:", second, "index scan count:", total)
    p.finish(first == ["a"] and second == ["b"] and total == 1,
             "only items carrying both index key attributes are in the index; removing them takes the item out")
finally:
    p.drop_table(TABLE)
