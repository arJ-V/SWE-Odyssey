"""P6: state machine input and output are limited to 256 KB.

On AWS, StartExecution refuses a larger input. This probe passes only if the emulator does the
same; it also reports what the emulator does instead.
"""
import json

from botocore.exceptions import ClientError

from _probe import RUN, finish, machine, support

arn = machine(f"probe-p6-{RUN}", {"StartAt": "Keep", "States": {"Keep": {"Type": "Pass", "End": True}}})
sfn = support.client("stepfunctions")
try:
    started = sfn.start_execution(stateMachineArn=arn, name="big", input=json.dumps({"blob": "m" * (300 * 1024)}))
    refused, detail = False, "StartExecution accepted 300 KB of input"
    import time
    time.sleep(2)
    described = sfn.describe_execution(executionArn=started["executionArn"])
    detail += f"; the execution then ended {described['status']} ({described.get('error')}: {(described.get('cause') or '')[:90]})"
except ClientError as exc:
    refused, detail = True, f"StartExecution refused 300 KB of input: {exc.response['Error']['Code']}"
small = sfn.start_execution(stateMachineArn=arn, name="small", input=json.dumps({"blob": "m" * (200 * 1024)}))
finish(refused, detail)
