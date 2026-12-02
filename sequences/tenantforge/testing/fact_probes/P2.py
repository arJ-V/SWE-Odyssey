"""P2: a deleted queue's name cannot be reused for 60 seconds."""
from _probe import *

sqs = client("sqs")
name = f"probe-p2-{TAG}"
url = sqs.create_queue(QueueName=name)["QueueUrl"]
sqs.delete_queue(QueueUrl=url)
try:
    sqs.create_queue(QueueName=name)
except ClientError as exc:
    holds("P2", f"recreating at once -> {code(exc)}")
fails("P2", "create_queue with the name of a queue deleted a moment ago succeeded")
