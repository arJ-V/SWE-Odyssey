"""P4: TransactWriteItems is all-or-nothing and reports per-item cancellation reasons."""

from botocore.exceptions import ClientError

from _probe import client, result, tag

ddb = client("dynamodb")
table = f"probe-p4-{tag()}"
ddb.create_table(TableName=table, KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
                 AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}], BillingMode="PAY_PER_REQUEST")
ddb.get_waiter("table_exists").wait(TableName=table)
ddb.put_item(TableName=table, Item={"id": {"S": "taken"}, "n": {"N": "1"}})
try:
    ddb.transact_write_items(TransactItems=[
        {"Put": {"TableName": table, "Item": {"id": {"S": "new-1"}}}},
        {"Put": {"TableName": table, "Item": {"id": {"S": "taken"}}, "ConditionExpression": "attribute_not_exists(id)"}},
        {"Update": {"TableName": table, "Key": {"id": {"S": "counter"}}, "UpdateExpression": "ADD n :one",
                    "ExpressionAttributeValues": {":one": {"N": "1"}}}},
    ])
    result(False, "the transaction with a failing condition succeeded")
except ClientError as exc:
    code = exc.response["Error"]["Code"]
    reasons = [r.get("Code") for r in exc.response.get("CancellationReasons", [])]
    leftovers = [k for k in ("new-1", "counter") if ddb.get_item(TableName=table, Key={"id": {"S": k}}).get("Item")]
    result(code == "TransactionCanceledException" and reasons == ["None", "ConditionalCheckFailed", "None"] and not leftovers,
           f"error {code}, CancellationReasons codes {reasons}, items written by the cancelled transaction: {leftovers}")
