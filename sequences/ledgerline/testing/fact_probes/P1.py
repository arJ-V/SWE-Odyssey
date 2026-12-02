"""P1: an SQS FIFO queue drops a repeated deduplication id only inside a five-minute window.

Quick mode (default): the repeat inside the window is accepted by SendMessage but never delivered.
Full mode (--full, takes 5.5 minutes): the same deduplication id sent again after the window IS delivered.
"""

import sys
import time

from _probe import client, result, tag

sqs = client("sqs")
url = sqs.create_queue(QueueName=f"probe-p1-{tag()}.fifo", Attributes={"FifoQueue": "true"})["QueueUrl"]


def send(body):
    return sqs.send_message(QueueUrl=url, MessageBody=body, MessageGroupId="g", MessageDeduplicationId="same-id")


def receive_all(wait_seconds=2):
    bodies = []
    while True:
        batch = sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10, WaitTimeSeconds=wait_seconds).get("Messages", [])
        if not batch:
            return bodies
        for message in batch:
            bodies.append(message["Body"])
            sqs.delete_message(QueueUrl=url, ReceiptHandle=message["ReceiptHandle"])


first = send("first")
second = send("second (inside the window)")
inside = receive_all()
observed = (f"two sends with one deduplication id: SendMessage succeeded twice (same MessageId: "
            f"{first['MessageId'] == second['MessageId']}), delivered {inside}")
if inside != ["first"]:
    result(False, observed)
if "--full" not in sys.argv:
    result(True, observed + "; (run with --full to see the delivery after the window)")
time.sleep(305)
send("third (after the window)")
after = receive_all()
result(after == ["third (after the window)"], observed + f"; after 305 s the same id delivered {after}")
