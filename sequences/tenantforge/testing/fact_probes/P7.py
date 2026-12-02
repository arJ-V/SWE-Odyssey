"""P7: StartExecution with a used name and different input fails; with identical input it returns the
existing execution."""
from _probe import *

sfn = client("stepfunctions")
definition = {"StartAt": "W", "States": {"W": {"Type": "Wait", "Seconds": 8, "End": True}}}
arn = sfn.create_state_machine(name=f"probe-p7-{TAG}", definition=json.dumps(definition), roleArn=role())["stateMachineArn"]
first = sfn.start_execution(stateMachineArn=arn, name="same", input=json.dumps({"a": 1}))["executionArn"]
notes = []
again = sfn.start_execution(stateMachineArn=arn, name="same", input=json.dumps({"a": 1}))["executionArn"]
notes.append(f"running, same name and input -> {'the same execution' if again == first else 'ANOTHER execution'}")
try:
    sfn.start_execution(stateMachineArn=arn, name="same", input=json.dumps({"a": 2}))
    fails("P7", "same name with different input was accepted")
except ClientError as exc:
    notes.append(f"running, same name, different input -> {code(exc)}")
wait(lambda: sfn.describe_execution(executionArn=first)["status"] == "SUCCEEDED", 60, "the execution to finish")
try:
    done = sfn.start_execution(stateMachineArn=arn, name="same", input=json.dumps({"a": 1}))["executionArn"]
    notes.append(f"finished, same name and input -> {'the same execution' if done == first else 'ANOTHER execution'}")
except ClientError as exc:
    notes.append(f"finished, same name and input -> {code(exc)}")
count = len(sfn.list_executions(stateMachineArn=arn)["executions"])
notes.append(f"executions listed: {count}")
if again == first and count == 1:
    holds("P7", "; ".join(notes))
fails("P7", "; ".join(notes))
