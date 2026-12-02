"""P8: TransactWriteItems is all-or-nothing and reports which condition failed."""
from botocore.exceptions import ClientError

from _probe import Report, SUFFIX, client

r = Report("P8")
ddb = client("dynamodb")
for name in (f"p8-payouts-{SUFFIX}", f"p8-policies-{SUFFIX}"):
    ddb.create_table(TableName=name, KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
                     AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}], BillingMode="PAY_PER_REQUEST")
payouts, policies = f"p8-payouts-{SUFFIX}", f"p8-policies-{SUFFIX}"
ddb.put_item(TableName=policies, Item={"id": {"S": "POL-1"}, "annual_limit": {"N": "500"}, "paid": {"N": "400"}})


def pay(payout_id, amount):
    ddb.transact_write_items(TransactItems=[
        {"Put": {"TableName": payouts, "Item": {"id": {"S": payout_id}, "amount": {"N": str(amount)}},
                 "ConditionExpression": "attribute_not_exists(id)"}},
        {"Update": {"TableName": policies, "Key": {"id": {"S": "POL-1"}},
                    "UpdateExpression": "ADD paid :a", "ConditionExpression": "paid <= :room",
                    "ExpressionAttributeValues": {":a": {"N": str(amount)}, ":room": {"N": str(500 - amount)}},
                    "ReturnValuesOnConditionCheckFailure": "ALL_OLD"}}])


pay("CLM-1:1", 100)
r.check(ddb.get_item(TableName=policies, Key={"id": {"S": "POL-1"}})["Item"]["paid"]["N"] == "500", "a transaction that fits commits both writes")
try:
    pay("CLM-2:1", 50)
    r.check(False, "over the limit: committed")
except ClientError as exc:
    reasons = [c.get("Code") for c in exc.response.get("CancellationReasons", [])]
    old = exc.response.get("CancellationReasons", [{}, {}])[1].get("Item")
    r.check(exc.response["Error"]["Code"] == "TransactionCanceledException" and reasons == ["None", "ConditionalCheckFailed"],
            f"over the limit: {exc.response['Error']['Code']}, reasons {reasons}, old item returned: {bool(old)}")
r.check("Item" not in ddb.get_item(TableName=payouts, Key={"id": {"S": "CLM-2:1"}}), "and the payout row of the cancelled transaction was not written")
try:
    pay("CLM-1:1", 0)
    r.check(False, "repeat of an existing payout id: committed")
except ClientError as exc:
    reasons = [c.get("Code") for c in exc.response.get("CancellationReasons", [])]
    r.check(reasons == ["ConditionalCheckFailed", "None"], f"repeat of an existing payout id: reasons {reasons}")
r.done()
