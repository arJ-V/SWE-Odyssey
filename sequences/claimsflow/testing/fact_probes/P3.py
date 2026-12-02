"""P3: in a Catch or Retry list States.ALL must come last, and a Lambda exception is matched by its
error type name."""
import json

from botocore.exceptions import ClientError

from _probe import Report, SUFFIX, client, function, machine, states_entered, wait_execution

r = Report("P3")
sfn = client("stepfunctions")
fn = function(f"p3-raise-{SUFFIX}", """
import time
class ClaimInvalid(Exception):
    pass
def handler(event, context):
    if event.get("mode") == "invalid":
        raise ClaimInvalid("species_required")
    if event.get("mode") == "sleep":
        time.sleep(30)
    raise RuntimeError("boom")
""")


def definition(catch, timeout=None):
    task = {"Type": "Task", "Resource": "arn:aws:states:::lambda:invoke",
            "Parameters": {"FunctionName": fn, "Payload.$": "$"}, "Catch": catch, "Next": "Done"}
    if timeout:
        task["TimeoutSeconds"] = timeout
    states = {"Work": task, "Done": {"Type": "Pass", "End": True}}
    for item in catch:
        states[item["Next"]] = {"Type": "Pass", "End": True}
    return {"StartAt": "Work", "States": states}


named_first = [{"ErrorEquals": ["ClaimInvalid"], "ResultPath": "$.error", "Next": "Invalid"},
               {"ErrorEquals": ["States.Timeout"], "ResultPath": "$.error", "Next": "TimedOut"},
               {"ErrorEquals": ["States.ALL"], "ResultPath": "$.error", "Next": "Other"}]
arn = machine(f"p3-good-{SUFFIX}", definition(named_first, timeout=3))
for mode, expected in (("invalid", "Invalid"), ("boom", "Other"), ("sleep", "TimedOut")):
    ex = sfn.start_execution(stateMachineArn=arn, input=json.dumps({"mode": mode}))["executionArn"]
    d = wait_execution(ex, 60)
    entered = states_entered(ex)
    error = json.loads(d.get("output") or "{}").get("error", {})
    r.check(expected in entered, f"mode={mode}: caught by {entered[-1]} (Error={error.get('Error')!r}, Cause={str(error.get('Cause'))[:60]!r})")

all_first = [{"ErrorEquals": ["States.ALL"], "ResultPath": "$.error", "Next": "Other"},
             {"ErrorEquals": ["States.Timeout"], "ResultPath": "$.error", "Next": "TimedOut"}]
try:
    arn = machine(f"p3-bad-{SUFFIX}", definition(all_first, timeout=3))
except ClientError as exc:
    r.check(True, f"a Catch with States.ALL before another catcher is rejected at creation: {exc.response['Error']['Code']}")
else:
    r.note("a Catch with States.ALL before States.Timeout is accepted at creation")
    ex = sfn.start_execution(stateMachineArn=arn, input=json.dumps({"mode": "sleep"}))["executionArn"]
    wait_execution(ex, 60)
    entered = states_entered(ex)
    r.check("Other" in entered and "TimedOut" not in entered,
            f"and at run time the catch-all, being first, takes the timeout: {entered}")
r.done()
