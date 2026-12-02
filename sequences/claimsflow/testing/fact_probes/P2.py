"""P2: a token is dead once the task times out (calls with it fail); heartbeats need
HeartbeatSeconds and SendTaskHeartbeat."""
import json
import time

from botocore.exceptions import ClientError

from _probe import Report, SUFFIX, client, machine, receive, states_entered, wait_execution

r = Report("P2")
sqs, sfn = client("sqs"), client("stepfunctions")
url = sqs.create_queue(QueueName=f"p2-{SUFFIX}")["QueueUrl"]


def definition(**limits):
    return {"StartAt": "Wait", "States": {
        "Wait": {"Type": "Task", "Resource": "arn:aws:states:::sqs:sendMessage.waitForTaskToken",
                 "Parameters": {"QueueUrl": url, "MessageBody": {"token.$": "$$.Task.Token"}}, **limits,
                 "Catch": [{"ErrorEquals": ["States.Timeout"], "ResultPath": "$.error", "Next": "TimedOut"}],
                 "Next": "Done"},
        "TimedOut": {"Type": "Pass", "End": True},
        "Done": {"Type": "Pass", "End": True}}}


arn = machine(f"p2-timeout-{SUFFIX}", definition(TimeoutSeconds=4))
ex = sfn.start_execution(stateMachineArn=arn, input="{}")["executionArn"]
token = json.loads(receive(url, 15)[0]["Body"])["token"]
started = time.time()
d = wait_execution(ex, 30)
r.check(d["status"] == "SUCCEEDED" and "TimedOut" in states_entered(ex),
        f"TimeoutSeconds=4 raised States.Timeout after {time.time() - started:.1f}s (states {states_entered(ex)})")
try:
    sfn.send_task_success(taskToken=token, output="{}")
    r.check(False, "SendTaskSuccess with the timed-out token was accepted")
except ClientError as exc:
    r.check(True, f"SendTaskSuccess with the timed-out token fails: {exc.response['Error']['Code']}")
try:
    sfn.send_task_heartbeat(taskToken=token)
    r.check(False, "SendTaskHeartbeat with the timed-out token was accepted")
except ClientError as exc:
    r.check(True, f"SendTaskHeartbeat with the timed-out token fails: {exc.response['Error']['Code']}")

arn = machine(f"p2-heartbeat-{SUFFIX}", definition(HeartbeatSeconds=4, TimeoutSeconds=60))
ex = sfn.start_execution(stateMachineArn=arn, input="{}")["executionArn"]
token = json.loads(receive(url, 15)[0]["Body"])["token"]
for _ in range(5):
    time.sleep(2)
    sfn.send_task_heartbeat(taskToken=token)
r.check(sfn.describe_execution(executionArn=ex)["status"] == "RUNNING",
        "with a heartbeat every 2s the task outlives HeartbeatSeconds=4 (still RUNNING after 10s)")
started = time.time()
d = wait_execution(ex, 30)
r.check(d["status"] == "SUCCEEDED" and "TimedOut" in states_entered(ex),
        f"without heartbeats it times out {time.time() - started:.1f}s later (caught as States.Timeout)")
r.done()
