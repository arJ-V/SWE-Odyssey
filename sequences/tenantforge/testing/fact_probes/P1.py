"""P1: creating an SQS queue whose name exists with different attributes is an error; with identical
attributes it returns the existing queue."""
from _probe import *

sqs = client("sqs")
name = f"probe-p1-{TAG}"
first = sqs.create_queue(QueueName=name, Attributes={"VisibilityTimeout": "20"})["QueueUrl"]
again = sqs.create_queue(QueueName=name, Attributes={"VisibilityTimeout": "20"})["QueueUrl"]
if again != first:
    fails("P1", f"identical attributes returned another queue: {again} vs {first}")
try:
    sqs.create_queue(QueueName=name, Attributes={"VisibilityTimeout": "45"})
except ClientError as exc:
    holds("P1", f"same attributes -> same URL; different attributes -> {code(exc)}: {exc.response['Error']['Message'][:120]}")
fails("P1", "create_queue with a different VisibilityTimeout succeeded")
