"""P16: every AWS client in the image works against this LocalStack image through the proxy, SQS
included: the AWS CLI the image ships (v2 2.27.50), boto3/botocore 1.35.99, and the provider's SQS
client (an OpenTofu apply of a queue; P1 applies one too).
"""

import json
import subprocess

from _probe import Checks, Root, client, tag, terraform_block

s = tag()
checks = Checks()


def cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["aws", *args, "--output", "json"], capture_output=True, text=True, timeout=120)


version = cli("--version").stdout.strip() or cli("--version").stderr.strip()
created = cli("sqs", "create-queue", "--queue-name", f"probe-p16-{s}-cli")
url = json.loads(created.stdout)["QueueUrl"] if created.returncode == 0 else None
sent = cli("sqs", "send-message", "--queue-url", url or "x", "--message-body", "hello") if url else created
got = cli("sqs", "get-queue-attributes", "--queue-url", url or "x", "--attribute-names", "All") if url else created
listed = cli("sqs", "list-queues", "--queue-name-prefix", f"probe-p16-{s}")
other = cli("s3api", "list-buckets")
checks.expect(all(x.returncode == 0 for x in (created, sent, got, listed, other)),
              f"{version}: create-queue {created.returncode}, send-message {sent.returncode}, "
              f"get-queue-attributes {got.returncode}, list-queues {listed.returncode}, s3api list-buckets "
              f"{other.returncode}" + ("" if created.returncode == 0 else f" ({created.stderr.strip()[-200:]})"))
import boto3  # noqa: E402
import botocore  # noqa: E402
sqs = client("sqs")
q = sqs.create_queue(QueueName=f"probe-p16-{s}-boto3")["QueueUrl"]
sqs.send_message(QueueUrl=q, MessageBody="hello")
msgs = sqs.receive_message(QueueUrl=q, WaitTimeSeconds=1).get("Messages", [])
checks.expect(len(msgs) == 1, f"boto3 {boto3.__version__} / botocore {botocore.__version__}: SQS create, send, receive")
root = Root("p16", {"main.tf": terraform_block() + f'resource "aws_sqs_queue" "q" {{\n  name = "probe-p16-{s}-tofu"\n}}\n'})
root.init()
applied = root.apply(check=False)
checks.expect(applied.returncode == 0, f"provider 5.82.2: aws_sqs_queue applied (exit {applied.returncode}, "
              f"{applied.seconds:.0f}s, most of it the provider's attribute-propagation wait)")
checks.finish(f"{version.split()[0] if version else 'aws cli'}, boto3 1.35.99 and provider 5.82.2 all call SQS "
              "successfully through the proxy as the builder")
