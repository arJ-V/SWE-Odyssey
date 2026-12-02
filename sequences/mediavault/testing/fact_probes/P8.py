"""P8: StartExecution with a name already used and different input fails with ExecutionAlreadyExists."""
import json

from botocore.exceptions import ClientError

from _probe import RUN, finish, machine, run_execution, support

arn = machine(f"probe-p8-{RUN}", {"StartAt": "Keep", "States": {"Keep": {"Type": "Pass", "End": True}}})
first = run_execution(arn, "render-a1", {"asset": "a1"})
sfn = support.client("stepfunctions")
codes = {}
for label, payload in (("different input", {"asset": "a1", "kind": "captions"}), ("same input", {"asset": "a1"})):
    try:
        sfn.start_execution(stateMachineArn=arn, name="render-a1", input=json.dumps(payload))
        codes[label] = "accepted"
    except ClientError as exc:
        codes[label] = exc.response["Error"]["Code"]
finish(first["status"] == "SUCCEEDED" and codes["different input"] == "ExecutionAlreadyExists",
       f"first run {first['status']}; reusing its name with {codes}")
