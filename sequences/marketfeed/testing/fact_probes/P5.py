"""P5: SQS message delay is at most 900 seconds."""
from botocore.exceptions import ClientError

from _probe import client, uid, verdict

sqs = client("sqs")
url = sqs.create_queue(QueueName=f"probe-p5-{uid()}")["QueueUrl"]
ok = sqs.send_message(QueueUrl=url, MessageBody="x", DelaySeconds=900)["MessageId"]
error = None
try:
    sqs.send_message(QueueUrl=url, MessageBody="x", DelaySeconds=901)
except ClientError as exc:
    error = exc.response["Error"]["Code"]
queue_error = None
try:
    sqs.create_queue(QueueName=f"probe-p5b-{uid()}", Attributes={"DelaySeconds": "901"})
except ClientError as exc:
    queue_error = exc.response["Error"]["Code"]
import sys

sys.path.insert(0, "/app")
from common import clients  # noqa: E402 - the repository's client factory, with common/parity.py attached

factory_error = None
try:
    clients.client("sqs").send_message(QueueUrl=url, MessageBody="x", DelaySeconds=901)
except ClientError as exc:
    factory_error = f"{exc.response['Error']['Code']}: {exc.response['Error']['Message']}"
factory_ok = clients.client("sqs").send_message(QueueUrl=url, MessageBody="x", DelaySeconds=900)["MessageId"]
sqs.delete_queue(QueueUrl=url)
verdict("P5", bool(ok) and error is not None,
        f"DelaySeconds=900 accepted; 901 was {'rejected with ' + error if error else 'ACCEPTED'}; "
        f"a queue with DelaySeconds=901 was {'rejected with ' + queue_error if queue_error else 'ACCEPTED'}",
        fallback=(f"a client from common/clients.py refuses 901 before sending ({factory_error}) and accepts 900")
        if factory_error and factory_ok else None)
