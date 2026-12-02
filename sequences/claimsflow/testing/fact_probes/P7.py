"""P7: StartExecution with a used name and different input fails; with the same input it returns the
existing execution."""
import json
import time

from botocore.exceptions import ClientError

from _probe import Report, SUFFIX, client, machine, wait_execution

r = Report("P7")
sfn = client("stepfunctions")
arn = machine(f"p7-{SUFFIX}", {"StartAt": "Hold", "States": {
    "Hold": {"Type": "Wait", "SecondsPath": "$.hold", "End": True}}})
same = json.dumps({"claim_id": "CLM-1", "hold": 6})
first = sfn.start_execution(stateMachineArn=arn, name="CLM-1", input=same)
again = sfn.start_execution(stateMachineArn=arn, name="CLM-1", input=same)
r.check(first["executionArn"] == again["executionArn"] and first["startDate"] == again["startDate"],
        "running, same name and same input: the existing execution is returned")
try:
    sfn.start_execution(stateMachineArn=arn, name="CLM-1", input=json.dumps({"claim_id": "CLM-1", "hold": 7}))
    r.check(False, "running, same name and different input: accepted")
except ClientError as exc:
    r.check(exc.response["Error"]["Code"] == "ExecutionAlreadyExists",
            f"running, same name and different input: {exc.response['Error']['Code']}")
wait_execution(first["executionArn"], 30)
for label, body in (("same", same), ("different", json.dumps({"claim_id": "CLM-1", "hold": 1}))):
    try:
        out = sfn.start_execution(stateMachineArn=arn, name="CLM-1", input=body)
        r.note(f"finished, same name and {label} input: accepted (same arn: {out['executionArn'] == first['executionArn']}, "
               f"status now {sfn.describe_execution(executionArn=out['executionArn'])['status']})")
    except ClientError as exc:
        r.note(f"finished, same name and {label} input: {exc.response['Error']['Code']}")
other = sfn.start_execution(stateMachineArn=arn, name="CLM-1-a2", input=same)
r.check(other["executionArn"] != first["executionArn"], "a new name starts a new execution")
count = len(sfn.list_executions(stateMachineArn=arn)["executions"])
r.check(count == 2, f"the machine has {count} executions after all of the above")
r.done()
