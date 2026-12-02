"""X2 (design probe): Step Functions on this image.

- a Wait state with SecondsPath waits about that long, then a Lambda task runs;
- StartExecution with a name that is already used: same input -> the same execution is returned
  (idempotent while it is running); a different input -> ExecutionAlreadyExists.
"""
import json, os, sys, time, uuid
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _probe as p
from botocore.exceptions import ClientError

FN, LOG, NAME = "probe-x2-fn", "probe-x2-log", f"probe-x2-{uuid.uuid4().hex[:6]}"
sfn, iam, ddb = p.client("stepfunctions"), p.client("iam"), p.client("dynamodb")
SOURCE = r'''
import json, os, time, boto3
ddb = boto3.client("dynamodb", endpoint_url=os.environ["AWS_ENDPOINT_URL"])
def handler(event, context):
    ddb.put_item(TableName=os.environ["LOG_TABLE"], Item={"PK": {"S": "RUN#" + event["id"]}, "at": {"N": str(time.time())}})
    return {"ok": True, "id": event["id"]}
'''
arn = None
try:
    p.table(LOG)
    fn_arn = p.function(FN, SOURCE, {"LOG_TABLE": LOG})
    role = p.role("probe-x2-sfn-role")
    definition = {"StartAt": "Wait", "States": {
        "Wait": {"Type": "Wait", "SecondsPath": "$.wait_sec", "Next": "Check"},
        "Check": {"Type": "Task", "Resource": "arn:aws:states:::lambda:invoke",
                  "Parameters": {"FunctionName": fn_arn, "Payload.$": "$"}, "OutputPath": "$.Payload", "End": True}}}
    arn = sfn.create_state_machine(name=NAME, definition=json.dumps(definition), roleArn=role)["stateMachineArn"]
    payload = json.dumps({"id": "one", "wait_sec": 6})
    started = time.time()
    first = sfn.start_execution(stateMachineArn=arn, name="exc-one", input=payload)
    again = sfn.start_execution(stateMachineArn=arn, name="exc-one", input=payload)
    p.say("same name, same input:", "same execution" if again["executionArn"] == first["executionArn"] else "different")
    try:
        sfn.start_execution(stateMachineArn=arn, name="exc-one", input=json.dumps({"id": "one", "wait_sec": 7}))
        other = "accepted"
    except ClientError as exc:
        other = exc.response["Error"]["Code"]
    p.say("same name, different input:", other)
    done = p.wait(lambda: sfn.describe_execution(executionArn=first["executionArn"])["status"] != "RUNNING", 40, 0.5)
    rows = [r for r in p.scan(LOG) if r["PK"]["S"] == "RUN#one"]
    waited = float(rows[0]["at"]["N"]) - started if rows else None
    status = sfn.describe_execution(executionArn=first["executionArn"])
    p.say("status:", status["status"], "output:", status.get("output"), "lambda ran after", waited, "s; runs:", len(rows))
    try:
        late = sfn.start_execution(stateMachineArn=arn, name="exc-one", input=payload)
        after = "same execution" if late["executionArn"] == first["executionArn"] else "new execution"
    except ClientError as exc:
        after = exc.response["Error"]["Code"]
    p.say("same name and input after it finished:", after)
    time.sleep(8)
    rows = [r for r in p.scan(LOG) if r["PK"]["S"] == "RUN#one"]
    executions = sfn.list_executions(stateMachineArn=arn)["executions"]
    p.say("executions:", [(e["name"], e["status"]) for e in executions], "lambda runs:", len(rows))
    p.finish(status["status"] == "SUCCEEDED" and waited is not None and 5 <= waited <= 12
             and again["executionArn"] == first["executionArn"] and other == "ExecutionAlreadyExists" and len(executions) == 1,
             f"waited {waited:.1f}s for a 6 s Wait; duplicate start is idempotent; different input -> {other}; after finish -> {after}")
finally:
    if arn:
        sfn.delete_state_machine(stateMachineArn=arn)
    p.drop_function(FN)
    p.drop_table(LOG)
    try:
        iam.delete_role(RoleName="probe-x2-sfn-role")
    except ClientError:
        pass
