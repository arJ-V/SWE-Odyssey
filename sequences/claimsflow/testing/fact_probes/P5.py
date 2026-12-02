"""P5: a FIFO queue's DLQ must be FIFO, and a failing message blocks its message group until it is
moved after maxReceiveCount."""
import json
import time

from botocore.exceptions import ClientError

from _probe import Report, SUFFIX, client, receive

r = Report("P5")
sqs = client("sqs")
arn = lambda url: sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
std_dlq = sqs.create_queue(QueueName=f"p5-dlq-{SUFFIX}")["QueueUrl"]
fifo_dlq = sqs.create_queue(QueueName=f"p5-dlq-{SUFFIX}.fifo", Attributes={"FifoQueue": "true"})["QueueUrl"]
main = sqs.create_queue(QueueName=f"p5-main-{SUFFIX}.fifo", Attributes={
    "FifoQueue": "true", "ContentBasedDeduplication": "true", "VisibilityTimeout": "2"})["QueueUrl"]

# (a) A standard queue as the DLQ of a FIFO queue. SQS refuses the pair; what does this image do?
mixed = sqs.create_queue(QueueName=f"p5-mixed-{SUFFIX}.fifo", Attributes={
    "FifoQueue": "true", "ContentBasedDeduplication": "true", "VisibilityTimeout": "1"})["QueueUrl"]
try:
    sqs.set_queue_attributes(QueueUrl=mixed, Attributes={"RedrivePolicy": json.dumps(
        {"deadLetterTargetArn": arn(std_dlq), "maxReceiveCount": 2})})
    refused = False
except ClientError as exc:
    refused = True
    r.check(True, f"a standard queue as the DLQ of a FIFO queue is refused: {exc.response['Error']['Code']}")
if not refused:
    r.note("a standard queue as the DLQ of a FIFO queue is ACCEPTED by SetQueueAttributes on this image (SQS refuses it)")
    sqs.send_message(QueueUrl=mixed, MessageBody="bad", MessageGroupId="g1")
    sqs.send_message(QueueUrl=mixed, MessageBody="next", MessageGroupId="g1")
    outcome, bodies = None, []
    deadline = time.time() + 10
    while time.time() < deadline and outcome is None:
        try:
            for m in sqs.receive_message(QueueUrl=mixed, MaxNumberOfMessages=1, WaitTimeSeconds=1).get("Messages", []):
                bodies.append(m["Body"])
                if m["Body"] != "bad":
                    sqs.delete_message(QueueUrl=mixed, ReceiptHandle=m["ReceiptHandle"])
        except ClientError as exc:
            outcome = f"{exc.response['Error']['Code']}: {exc.response['Error']['Message'][:110]}"
    in_std = [m["Body"] for m in receive(std_dlq, 3)]
    r.check(outcome is not None and "next" not in bodies and not in_std,
            f"but the pair does not work: once 'bad' is due to move, ReceiveMessage on the FIFO queue fails ({outcome}); "
            f"receives before that: {bodies}; standard DLQ holds {in_std}")
    try:
        sqs.receive_message(QueueUrl=mixed, MaxNumberOfMessages=1, WaitTimeSeconds=1)
        r.note("a later ReceiveMessage on that queue succeeds again")
    except ClientError as exc:
        r.note(f"and every later ReceiveMessage on that queue fails the same way ({exc.response['Error']['Code']})")

# Without a redrive policy a message that is never deleted blocks its group indefinitely.
for name, group in (("bad", "g1"), ("next", "g1"), ("other", "g2")):
    sqs.send_message(QueueUrl=main, MessageBody=name, MessageGroupId=group)
seen = []
deadline = time.time() + 9
while time.time() < deadline:
    for m in sqs.receive_message(QueueUrl=main, MaxNumberOfMessages=1, WaitTimeSeconds=1).get("Messages", []):
        seen.append(m["Body"])
        if m["Body"] != "bad":
            sqs.delete_message(QueueUrl=main, ReceiptHandle=m["ReceiptHandle"])
r.check("next" not in seen and "other" in seen and seen.count("bad") >= 3,
        f"no redrive policy: 'bad' is redelivered forever and 'next' (same group) never arrives; receives: {seen}")

sqs.set_queue_attributes(QueueUrl=main, Attributes={"RedrivePolicy": json.dumps(
    {"deadLetterTargetArn": arn(fifo_dlq), "maxReceiveCount": 3})})
r.check("RedrivePolicy" in sqs.get_queue_attributes(QueueUrl=main, AttributeNames=["All"])["Attributes"],
        "a FIFO queue as the DLQ attaches")
seen = []
deadline = time.time() + 14
while time.time() < deadline and "next" not in seen:
    for m in sqs.receive_message(QueueUrl=main, MaxNumberOfMessages=1, WaitTimeSeconds=1).get("Messages", []):
        seen.append(m["Body"])
        if m["Body"] != "bad":
            sqs.delete_message(QueueUrl=main, ReceiptHandle=m["ReceiptHandle"])
dead = receive(fifo_dlq, 5)
r.check("next" in seen, f"with the policy, 'next' is delivered once 'bad' has used its receives; receives: {seen}")
r.check([m["Body"] for m in dead] == ["bad"] and dead[0]["Attributes"].get("MessageGroupId") == "g1",
        f"'bad' is in the FIFO DLQ with its group: {[(m['Body'], m['Attributes'].get('MessageGroupId')) for m in dead]}")
r.done()
