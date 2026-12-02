"""Extra (not in the design's list): an execution that is running when the state machine is updated
keeps the definition it started with, while the Lambda code it calls is whatever is deployed."""
import json

from _probe import Report, SUFFIX, client, machine, role, states_entered, wait_execution

r = Report("P7b")
sfn = client("stepfunctions")


def definition(after):
    return {"StartAt": "Hold", "States": {"Hold": {"Type": "Wait", "Seconds": 5, "Next": after},
                                           after: {"Type": "Pass", "End": True}}}


arn = machine(f"p7b-{SUFFIX}", definition("OldStep"))
ex = sfn.start_execution(stateMachineArn=arn, input="{}")["executionArn"]
sfn.update_state_machine(stateMachineArn=arn, definition=json.dumps(definition("NewStep")), roleArn=role())
wait_execution(ex, 30)
r.check(states_entered(ex) == ["Hold", "OldStep"], f"started before the update: {states_entered(ex)}")
ex = sfn.start_execution(stateMachineArn=arn, input="{}")["executionArn"]
wait_execution(ex, 30)
r.check(states_entered(ex) == ["Hold", "NewStep"], f"started after the update: {states_entered(ex)}")
r.done()
