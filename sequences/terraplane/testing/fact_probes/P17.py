"""P17: whether SQS on 4.14.0 resolves a queue by the region in its URL or by the signing region, and
whether StartMessageMoveTask exists.

A queue is created in us-east-1. Its URL is then used from a client that signs for us-west-2, and a
URL rewritten to us-west-2 is used from a us-east-1 client. Then a message is put into a dead-letter
queue and StartMessageMoveTask is called on it.
"""

import json
import time

from botocore.exceptions import ClientError

from _probe import Checks, client, tag

s = tag()
checks = Checks()
east, west = client("sqs"), client("sqs", "us-west-2")
url = east.create_queue(QueueName=f"probe-p17-{s}")["QueueUrl"]


def attempt(sqs, queue_url: str) -> str:
    try:
        sqs.send_message(QueueUrl=queue_url, MessageBody="x")
        return "found"
    except ClientError as exc:
        return exc.response["Error"].get("Code", "?")


signed_west = attempt(west, url)
rewritten = url.replace("us-east-1", "us-west-2")
url_west = attempt(east, rewritten)
by = ("the region in the URL" if signed_west == "found" and url_west != "found" else
      "the signing region" if signed_west != "found" and url_west == "found" else
      f"neither cleanly (west-signed {signed_west}, west URL {url_west})")
checks.expect(True, f"us-east-1 URL signed for us-west-2: {signed_west}; URL rewritten to us-west-2 signed for "
                    f"us-east-1: {url_west} -> resolved by {by}")
dlq = east.create_queue(QueueName=f"probe-p17-{s}-dlq")["QueueUrl"]
dlq_arn = east.get_queue_attributes(QueueUrl=dlq, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
src = east.create_queue(QueueName=f"probe-p17-{s}-src", Attributes={"RedrivePolicy": json.dumps(
    {"deadLetterTargetArn": dlq_arn, "maxReceiveCount": "1"})})["QueueUrl"]
east.send_message(QueueUrl=dlq, MessageBody="moved?")
try:
    handle = east.start_message_move_task(SourceArn=dlq_arn)["TaskHandle"]
    time.sleep(3)
    tasks = east.list_message_move_tasks(SourceArn=dlq_arn).get("Results", [])
    left = int(east.get_queue_attributes(QueueUrl=dlq, AttributeNames=["ApproximateNumberOfMessages"])
               ["Attributes"]["ApproximateNumberOfMessages"])
    move = f"exists (TaskHandle returned; status {[t.get('Status') for t in tasks]}; {left} message(s) left in the DLQ)"
except ClientError as exc:
    move = f"fails: {exc.response['Error'].get('Code')} {exc.response['Error'].get('Message', '')[:100]}"
checks.expect(True, f"StartMessageMoveTask {move}")
checks.finish(f"SQS resolves a queue by {by}; StartMessageMoveTask {move.split(' (')[0]}")
