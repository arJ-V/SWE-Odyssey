"""P4: a Choice state's numeric comparison does not match a string value; the default branch is taken."""
import json

from _probe import Report, SUFFIX, client, machine, states_entered, wait_execution

r = Report("P4")
sfn = client("stepfunctions")
arn = machine(f"p4-{SUFFIX}", {"StartAt": "Route", "States": {
    "Route": {"Type": "Choice", "Choices": [
        {"And": [{"Variable": "$.amount", "NumericGreaterThanEquals": 0},
                 {"Variable": "$.amount", "NumericLessThan": 200}], "Next": "Small"},
        {"Variable": "$.amount", "NumericGreaterThanEquals": 200, "Next": "Large"},
        {"Variable": "$.amount", "StringLessThan": "0000000200.00", "Next": "SmallText"}],
        "Default": "Unmatched"},
    "Small": {"Type": "Pass", "End": True}, "Large": {"Type": "Pass", "End": True},
    "SmallText": {"Type": "Pass", "End": True}, "Unmatched": {"Type": "Pass", "End": True}}})
for amount, expected in ((150, "Small"), (150.5, "Small"), (800, "Large"), ("150", "Unmatched"), ("150.00", "Unmatched"),
                         ("0000000150.00", "SmallText"), ("0000000800.00", "Unmatched")):
    ex = sfn.start_execution(stateMachineArn=arn, input=json.dumps({"amount": amount}))["executionArn"]
    d = wait_execution(ex, 30)
    entered = states_entered(ex)
    r.check(d["status"] == "SUCCEEDED" and entered[-1] == expected, f"amount={amount!r}: {d['status']}, went to {entered[-1]}")
r.done()
