"""P8: StartExecution with a used name and different input fails."""
import json
import time
from botocore.exceptions import ClientError
from _probe import TAG, client, finish, iso, role

sfn = client("stepfunctions")
definition = {"StartAt": "Hold", "States": {"Hold": {"Type": "Wait", "TimestampPath": "$.publish_at", "End": True}}}
machine = sfn.create_state_machine(name=f"probe-p8-{TAG}", definition=json.dumps(definition),
                                   roleArn=role(f"probe-p8-{TAG}", "states.amazonaws.com"))["stateMachineArn"]


def start(publish_at):
    try:
        return sfn.start_execution(stateMachineArn=machine, name=f"article-{TAG}", input=json.dumps({"publish_at": publish_at}))["executionArn"]
    except ClientError as exc:
        return exc.response["Error"]["Code"]


later = iso(time.time() + 120)
first = start(later)
same = start(later)
other = start(iso(time.time() + 300))
sfn.stop_execution(executionArn=first)
after_stop = start(iso(time.time() + 300))
finish("P8", other == "ExecutionAlreadyExists" and after_stop == "ExecutionAlreadyExists",
       f"same name + same input while running -> {'the same execution' if same == first else same}; same name + other input -> {other}; "
       f"same name after the first was stopped -> {after_stop}")
