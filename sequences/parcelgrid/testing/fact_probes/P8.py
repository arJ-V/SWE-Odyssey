"""P8: SQS message delay is at most 900 seconds."""
import os, sys, uuid
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _probe as p
from botocore.exceptions import ClientError

sqs = p.client("sqs")
url = sqs.create_queue(QueueName=f"probe-p8-{uuid.uuid4().hex[:6]}")["QueueUrl"]
try:
    ok = sqs.send_message(QueueUrl=url, MessageBody="x", DelaySeconds=900)["MessageId"]
    errors = {}
    try:
        sqs.send_message(QueueUrl=url, MessageBody="x", DelaySeconds=3600)
        errors["message"] = None
    except ClientError as exc:
        errors["message"] = exc.response["Error"]["Code"]
    try:
        sqs.set_queue_attributes(QueueUrl=url, Attributes={"DelaySeconds": "3600"})
        errors["queue"] = None
    except ClientError as exc:
        errors["queue"] = exc.response["Error"]["Code"]
    p.say("DelaySeconds=900 accepted:", bool(ok), "| DelaySeconds=3600 ->", errors)
    p.finish(bool(ok) and all(errors.values()),
             f"send_message with DelaySeconds=3600 is refused ({errors['message']}); the queue attribute too ({errors['queue']})")
finally:
    sqs.delete_queue(QueueUrl=url)
