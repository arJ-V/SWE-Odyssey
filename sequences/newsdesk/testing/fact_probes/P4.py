"""P4: a Step Functions Wait on a timestamp needs ISO-8601 with a zone; a past time proceeds at once;
a running execution's input cannot be changed."""
import json
import time
from _probe import TAG, client, finish, iso, role

sfn = client("stepfunctions")
definition = {"StartAt": "Hold", "States": {"Hold": {"Type": "Wait", "TimestampPath": "$.publish_at", "Next": "Done"},
                                            "Done": {"Type": "Pass", "End": True}}}
machine = sfn.create_state_machine(name=f"probe-p4-{TAG}", definition=json.dumps(definition),
                                   roleArn=role(f"probe-p4-{TAG}", "states.amazonaws.com"))["stateMachineArn"]


def run(label, publish_at, wait):
    arn = sfn.start_execution(stateMachineArn=machine, name=f"{label}-{TAG}", input=json.dumps({"publish_at": publish_at}))["executionArn"]
    start = time.time()
    while time.time() - start < wait:
        status = sfn.describe_execution(executionArn=arn)["status"]
        if status != "RUNNING":
            break
        time.sleep(0.3)
    return arn, status, time.time() - start


now = time.time()
_, past, past_s = run("past", iso(now - 3600), 10)
_, zulu, zulu_s = run("zulu", iso(now + 4), 15)
_, micro, _ = run("micro", iso(now + 2, ".123456Z"), 15)
_, naive, _ = run("naive", iso(now + 2, ""), 8)
_, offset, _ = run("offset", time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now + 2 + 9 * 3600)) + "+09:00", 8)
_, plus00, _ = run("plus00", iso(now + 2, "+00:00"), 8)
running, status, _ = run("held", iso(now + 120), 1)
api = [name for name in sfn.meta.service_model.operation_names if "Input" in name or name.startswith("UpdateExecution")]
sfn.stop_execution(executionArn=running)
holds = (past == "SUCCEEDED" and past_s < 5 and zulu == "SUCCEEDED" and 2 < zulu_s < 12 and naive == "FAILED"
         and status == "RUNNING" and not api)
finish("P4", holds,
       f"past time -> {past} in {past_s:.1f}s; +4s (Z) -> {zulu} after {zulu_s:.1f}s; microseconds + Z -> {micro}; "
       f"no zone -> {naive}; +09:00 offset -> {offset}; +00:00 offset -> {plus00} "
       "(this emulator accepts only the Z form); a running execution has no update-input operation "
       f"(API operations touching execution input: {api or 'none'})")
