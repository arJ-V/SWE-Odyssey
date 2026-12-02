"""Extra: the shapes the claim machine relies on, on this image: a Lambda callback task
(lambda:invoke.waitForTaskToken) with TimeoutSecondsPath, a Catch that loops back into the state
through a Pass state, a Choice on IsPresent, and a Lambda that times out being reported as an error.

A second machine shows the quirk: a Catch whose Next is its own state is not followed."""
import json
import time

from _probe import Report, SUFFIX, client, function, machine, states_entered, wait_execution

r = Report("X1")
sfn, ddb = client("stepfunctions"), client("dynamodb")
table = f"x1-{SUFFIX}"
ddb.create_table(TableName=table, KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
                 AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}], BillingMode="PAY_PER_REQUEST")
fn = function(f"x1-park-{SUFFIX}", """
import boto3, os, time
ddb = boto3.client("dynamodb", endpoint_url=os.environ["AWS_ENDPOINT_URL"])
def handler(event, context):
    if event.get("sleep"):
        time.sleep(event["sleep"])
    ddb.put_item(TableName=os.environ["TABLE"], Item={"id": {"S": f"{event['claim_id']}#{time.time()}"},
                 "token": {"S": event.get("task_token", "")}, "round": {"N": str(event.get("round", 0))}})
    return {"parked": True}
""", env={"TABLE": table}, timeout=3)
arn = machine(f"x1-{SUFFIX}", {"StartAt": "Entry", "States": {
    "Entry": {"Type": "Choice", "Choices": [
        {"And": [{"Variable": "$.resume_at", "IsPresent": True}, {"Variable": "$.resume_at", "StringEquals": "Review"}], "Next": "Review"}],
        "Default": "First"},
    "First": {"Type": "Pass", "Next": "Review"},
    "Review": {"Type": "Task", "Resource": "arn:aws:states:::lambda:invoke.waitForTaskToken",
               "Parameters": {"FunctionName": fn, "Payload": {"claim_id.$": "$.claim_id", "task_token.$": "$$.Task.Token"}},
               "TimeoutSecondsPath": "$.wait_sec", "ResultPath": "$.review",
               "Catch": [{"ErrorEquals": ["States.Timeout"], "ResultPath": "$.timeout", "Next": "Again"},
                         {"ErrorEquals": ["States.ALL"], "ResultPath": "$.error", "Next": "Failed"}],
               "Next": "Done"},
    "Again": {"Type": "Pass", "Next": "Review"},
    "Done": {"Type": "Pass", "End": True}, "Failed": {"Type": "Fail", "Error": "WorkflowFailed"}}})
ex = sfn.start_execution(stateMachineArn=arn, input=json.dumps({"claim_id": "C1", "wait_sec": 4}))["executionArn"]
time.sleep(11)
rows = ddb.scan(TableName=table)["Items"]
tokens = [i["token"]["S"] for i in sorted(rows, key=lambda i: i["id"]["S"])]
r.check(len(tokens) >= 3 and len(set(tokens)) == len(tokens) and all(tokens),
        f"TimeoutSecondsPath=4 with a Catch that loops back through a Pass state: {len(tokens)} entries in 11s, each with its own token")
try:
    sfn.send_task_success(taskToken=tokens[0], output="{}")
    r.check(False, "the first (timed-out) token still works")
except Exception as exc:
    r.check(True, f"the first token is dead: {type(exc).__name__}")
for _ in range(10):   # the latest token may time out between the read and the call: take the next one
    rows = ddb.scan(TableName=table)["Items"]
    latest = sorted(rows, key=lambda i: i["id"]["S"])[-1]["token"]["S"]
    try:
        sfn.send_task_success(taskToken=latest, output=json.dumps({"decision": "approve"}))
        break
    except sfn.exceptions.InvalidToken:
        time.sleep(1)
d = wait_execution(ex, 20)
r.check(d["status"] == "SUCCEEDED" and json.loads(d["output"]).get("review") == {"decision": "approve"},
        f"the latest token completes it: {d['status']} {d.get('output')}")
ex = sfn.start_execution(stateMachineArn=arn, input=json.dumps({"claim_id": "C2", "wait_sec": 30, "resume_at": "Review"}))["executionArn"]
time.sleep(3)
r.check(states_entered(ex) == ["Entry", "Review"], f"an entry Choice on IsPresent(resume_at) jumps to the named state: {states_entered(ex)}")
sfn.stop_execution(executionArn=ex)

direct = machine(f"x1-direct-{SUFFIX}", {"StartAt": "Review", "States": {
    "Review": {"Type": "Task", "Resource": "arn:aws:states:::lambda:invoke.waitForTaskToken",
               "Parameters": {"FunctionName": fn, "Payload": {"claim_id": "C4", "task_token.$": "$$.Task.Token"}},
               "TimeoutSeconds": 3, "ResultPath": "$.review",
               "Catch": [{"ErrorEquals": ["States.Timeout"], "ResultPath": "$.timeout", "Next": "Review"}],
               "Next": "Done"},
    "Done": {"Type": "Pass", "End": True}}})
ex = sfn.start_execution(stateMachineArn=direct, input="{}")["executionArn"]
d = wait_execution(ex, 20)
r.check(states_entered(ex) == ["Review", "Done"],
        f"quirk: a Catch whose Next is its own state is not followed; after the timeout the states were {states_entered(ex)} ({d['status']})")

slow = machine(f"x1-slow-{SUFFIX}", {"StartAt": "Work", "States": {
    "Work": {"Type": "Task", "Resource": "arn:aws:states:::lambda:invoke",
             "Parameters": {"FunctionName": fn, "Payload": {"claim_id": "C3", "sleep": 10}}, "ResultPath": "$.error",
             "Catch": [{"ErrorEquals": ["States.ALL"], "ResultPath": "$.error", "Next": "Caught"}], "Next": "Done"},
    "Caught": {"Type": "Pass", "End": True}, "Done": {"Type": "Pass", "End": True}}})
ex = sfn.start_execution(stateMachineArn=slow, input="{}")["executionArn"]
started = time.time()
d = wait_execution(ex, 40)
err = json.loads(d.get("output") or "{}").get("error", {})
r.check("Caught" in states_entered(ex), f"a Lambda that exceeds its own timeout (3s) is an error after {time.time() - started:.1f}s: "
                                        f"Error={err.get('Error')!r} Cause={str(err.get('Cause'))[:80]!r}")
r.done()
