"""P9: SNS can deliver a notification more than once.

The emulator never duplicates a delivery by itself, so the fallback is used: the same notification
is published again (as graders do with the verifier key). The probe shows that a re-sent
notification reaches a Lambda subscriber as a second, separate invocation with the same Message.
"""
import json

from _probe import TAG, client, make_function, result, wait

sns, lam, ddb = client("sns"), client("lambda"), client("dynamodb")
name = f"p9-{TAG}"
ddb.create_table(TableName=name, KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}],
                 AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}], BillingMode="PAY_PER_REQUEST")
ddb.get_waiter("table_exists").wait(TableName=name, WaiterConfig={"Delay": 1})
SOURCE = '''
import json, os, boto3
ddb = boto3.client("dynamodb", endpoint_url=os.environ["AWS_ENDPOINT_URL"])
def handler(event, context):
    for record in event["Records"]:
        message = json.loads(record["Sns"]["Message"])
        ddb.update_item(TableName=os.environ["TABLE"], Key={"pk": {"S": message["AlarmName"] + "#" + message["StateChangeTime"]}},
                        UpdateExpression="ADD seen :one SET ids = list_append(if_not_exists(ids, :e), :id)",
                        ExpressionAttributeValues={":one": {"N": "1"}, ":e": {"L": []}, ":id": {"L": [{"S": record["Sns"]["MessageId"]}]}})
'''
arn = make_function(name, SOURCE, env={"TABLE": name})
topic = sns.create_topic(Name=name)["TopicArn"]
lam.add_permission(FunctionName=name, StatementId="sns", Action="lambda:InvokeFunction", Principal="sns.amazonaws.com", SourceArn=topic)
sns.subscribe(TopicArn=topic, Protocol="lambda", Endpoint=arn)
message = json.dumps({"AlarmName": "fp-low-battery-dev-0001", "NewStateValue": "ALARM", "StateChangeTime": "2026-01-01T00:00:00.000+0000"})
sns.publish(TopicArn=topic, Message=message)
first = wait(lambda: ddb.scan(TableName=name, ConsistentRead=True)["Items"], 60)
sns.publish(TopicArn=topic, Message=message)
items = wait(lambda: (lambda i: i if i and i[0]["seen"]["N"] == "2" else None)(ddb.scan(TableName=name, ConsistentRead=True)["Items"]), 60)
seen = items[0]["seen"]["N"] if items else (first[0]["seen"]["N"] if first else "0")
result("P9", seen == "2", f"one publish -> one invocation (no spontaneous duplicate on this emulator); the same Message "
       f"published again -> the subscriber ran {seen} times for the same alarm and state-change time (fallback: the verifier re-sends)")
