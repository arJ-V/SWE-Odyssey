"""P1: standard SQS queues deliver at least once and in no guaranteed order."""
import time
from _probe import TAG, client, finish

sqs = client("sqs")
url = sqs.create_queue(QueueName=f"probe-p1-{TAG}", Attributes={"VisibilityTimeout": "2"})["QueueUrl"]
sqs.send_message(QueueUrl=url, MessageBody="once")
first = sqs.receive_message(QueueUrl=url, WaitTimeSeconds=2).get("Messages", [])
time.sleep(3)   # not deleted: the visibility timeout passes
again = sqs.receive_message(QueueUrl=url, WaitTimeSeconds=3, AttributeNames=["ApproximateReceiveCount"]).get("Messages", [])
redelivered = bool(first and again and again[0]["Body"] == "once" and again[0]["Attributes"]["ApproximateReceiveCount"] == "2")
sqs.delete_message(QueueUrl=url, ReceiptHandle=again[0]["ReceiptHandle"]) if again else None

reordered = 0
for trial in range(5):
    for i in range(10):
        sqs.send_message(QueueUrl=url, MessageBody=str(i))
    got = []
    deadline = time.time() + 10
    while len(got) < 10 and time.time() < deadline:
        for m in sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10, WaitTimeSeconds=1).get("Messages", []):
            got.append(int(m["Body"]))
            sqs.delete_message(QueueUrl=url, ReceiptHandle=m["ReceiptHandle"])
    reordered += got != sorted(got)
sqs.delete_queue(QueueUrl=url)
finish("P1", redelivered and reordered > 0,
       f"a message that is received but not deleted is delivered again (receive count 2): {redelivered}; "
       f"{reordered} of 5 runs of 10 messages came back out of send order")
