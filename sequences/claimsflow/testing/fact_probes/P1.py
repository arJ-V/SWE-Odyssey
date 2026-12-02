"""P1: a callback task receives its token only if the task parameters pass $$.Task.Token, and
SendTaskSuccess output must be a JSON string."""
import json
import time

from botocore.exceptions import ClientError, ParamValidationError

from _probe import ACCOUNT, Report, SUFFIX, client, machine, receive, wait_execution

r = Report("P1")
sqs, sfn = client("sqs"), client("stepfunctions")
url = sqs.create_queue(QueueName=f"p1-{SUFFIX}")["QueueUrl"]


def definition(with_token):
    body = {"claim.$": "$.claim"}
    if with_token:
        body["token.$"] = "$$.Task.Token"
    return {"StartAt": "Wait", "States": {"Wait": {
        "Type": "Task", "Resource": "arn:aws:states:::sqs:sendMessage.waitForTaskToken",
        "Parameters": {"QueueUrl": url, "MessageBody": body}, "TimeoutSeconds": 20, "End": True}}}


try:
    without = machine(f"p1-without-{SUFFIX}", definition(False))
    created = True
except ClientError as exc:
    created = False
    r.note(f"a waitForTaskToken task without $$.Task.Token is rejected at creation: {exc.response['Error']['Code']}")
if created:
    r.note("a waitForTaskToken task without $$.Task.Token in its parameters is accepted at creation")
    ex = sfn.start_execution(stateMachineArn=without, input=json.dumps({"claim": "a"}))["executionArn"]
    got = receive(url, 15)
    body = json.loads(got[0]["Body"]) if got else None
    r.check(body is not None and "token" not in body, f"without the parameter the task's message carries no token: {body}")
    time.sleep(2)
    r.check(sfn.describe_execution(executionArn=ex)["status"] == "RUNNING", "and the execution keeps waiting")
    sfn.stop_execution(executionArn=ex)

with_token = machine(f"p1-with-{SUFFIX}", definition(True))
ex = sfn.start_execution(stateMachineArn=with_token, input=json.dumps({"claim": "b"}))["executionArn"]
got = receive(url, 15)
token = json.loads(got[0]["Body"]).get("token") if got else None
r.check(bool(token), f"with the parameter the message carries a token ({(token or '')[:24]}...)")
try:
    sfn.send_task_success(taskToken=token, output={"decision": "approve"})
    r.check(False, "a dict as output was accepted")
except ParamValidationError as exc:
    r.check(True, f"a dict as output is refused by the client: {str(exc).splitlines()[-1][:90]}")
sfn.send_task_success(taskToken=token, output=json.dumps({"decision": "approve"}))
d = wait_execution(ex, 20)
r.check(d["status"] == "SUCCEEDED" and json.loads(d["output"]) == {"decision": "approve"},
        f"after SendTaskSuccess with a JSON string the execution is {d['status']}, output {d.get('output')}")
try:
    sfn.send_task_success(taskToken=token, output="{}")
    r.check(False, "a second SendTaskSuccess with a used token was accepted")
except ClientError as exc:
    r.check(True, f"a second SendTaskSuccess with the used token fails: {exc.response['Error']['Code']}")
ex = sfn.start_execution(stateMachineArn=with_token, input=json.dumps({"claim": "c"}))["executionArn"]
token = json.loads(receive(url, 15)[0]["Body"])["token"]
try:
    sfn.send_task_success(taskToken=token, output="approve")
    d = wait_execution(ex, 20)
    r.check(d["status"] == "FAILED", f"a string that is not JSON is accepted by the call, and the execution is then {d['status']} "
                                     f"({d.get('error')}: {str(d.get('cause'))[:80]})")
except ClientError as exc:
    r.check(exc.response["Error"]["Code"] == "InvalidOutput", f"a string that is not JSON is refused: {exc.response['Error']['Code']}")
try:
    sfn.send_task_success(taskToken="", output="{}")
    r.check(False, "an empty token was accepted")
except (ParamValidationError, ClientError) as exc:
    r.check(True, f"an empty token is refused: {type(exc).__name__}")
r.done()
