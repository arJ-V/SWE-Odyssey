"""P5: Step Functions keeps a task's input only if ResultPath keeps it, and a Lambda error surfaces
under its error name (the exception class) for Retry and Catch."""

import json
import time

from _probe import client, function, result, role, tag

t = tag()
sfn = client("stepfunctions")
SOURCE = '''
class LedgerBusy(Exception):
    pass
calls = {"n": 0}
def handler(event, context):
    if event.get("mode") == "fail":
        raise LedgerBusy("the ledger is busy")
    return {"echo": event.get("value")}
'''
arn = function(f"probe-p5-{t}", SOURCE)
definition = {
    "StartAt": "Keep",
    "States": {
        "Keep": {"Type": "Task", "Resource": arn, "Parameters": {"value.$": "$.value"}, "ResultPath": "$.kept", "Next": "Replace"},
        "Replace": {"Type": "Task", "Resource": arn, "Parameters": {"value": "replaced"}, "Next": "Fail"},
        "Fail": {"Type": "Task", "Resource": arn, "Parameters": {"mode": "fail"},
                 "Retry": [{"ErrorEquals": ["LedgerBusy"], "IntervalSeconds": 1, "MaxAttempts": 2, "BackoffRate": 1.0}],
                 "Catch": [{"ErrorEquals": ["LedgerBusy"], "ResultPath": "$.error", "Next": "Caught"}],
                 "Next": "NotReached"},
        "Caught": {"Type": "Pass", "End": True},
        "NotReached": {"Type": "Fail", "Error": "NotReached"},
    },
}
machine = sfn.create_state_machine(name=f"probe-p5-{t}", definition=json.dumps(definition), roleArn=role(f"probe-p5-sfn-{t}"))["stateMachineArn"]
execution = sfn.start_execution(stateMachineArn=machine, name=f"run-{t}", input=json.dumps({"value": 7, "other": "kept?"}))["executionArn"]
deadline = time.time() + 120
while True:
    described = sfn.describe_execution(executionArn=execution)
    if described["status"] != "RUNNING" or time.time() > deadline:
        break
    time.sleep(1)
history = sfn.get_execution_history(executionArn=execution, maxResults=200)["events"]
after_keep = next(json.loads(e["stateExitedEventDetails"]["output"]) for e in history
                  if e["type"] == "TaskStateExited" and e["stateExitedEventDetails"]["name"] == "Keep")
after_replace = next(json.loads(e["stateExitedEventDetails"]["output"]) for e in history
                     if e["type"] == "TaskStateExited" and e["stateExitedEventDetails"]["name"] == "Replace")
attempts = sum(1 for e in history if e["type"] in ("LambdaFunctionFailed", "TaskFailed"))
output = json.loads(described.get("output") or "{}")
caught = (output.get("error") or {}).get("Error")
holds = (described["status"] == "SUCCEEDED" and after_keep.get("other") == "kept?" and after_keep.get("kept") == {"echo": 7}
         and after_replace == {"echo": "replaced"} and caught == "LedgerBusy" and attempts == 3)
# the same name refused or reused?
try:
    again = sfn.start_execution(stateMachineArn=machine, name=f"run-{t}", input=json.dumps({"value": 7, "other": "kept?"}))
    same_name = f"second StartExecution with the same name and input returned {'the same' if again['executionArn'] == execution else 'a new'} execution"
except Exception as exc:  # noqa: BLE001
    same_name = f"second StartExecution with the same name raised {type(exc).__name__}"
try:
    sfn.start_execution(stateMachineArn=machine, name=f"run-{t}", input=json.dumps({"value": 8}))
    other_input = "same name with another input was accepted"
except Exception as exc:  # noqa: BLE001
    other_input = f"same name with another input raised {type(exc).__name__}"
result(holds, f"status {described['status']}; output after ResultPath=$.kept: {after_keep}; after a task without ResultPath: "
              f"{after_replace}; failed attempts {attempts} (1 + 2 retries); Catch saw Error={caught!r}; {same_name}; {other_input}")
