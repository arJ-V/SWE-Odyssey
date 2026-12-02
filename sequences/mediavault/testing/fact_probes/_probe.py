"""Shared setup for the fact probes. Run inside the dev stack's workstation:

    devstack.py sh sequences/mediavault -- python3 /seq/testing/fact_probes/P1.py

Each probe creates its own resources (names start with "probe-"), prints what it saw and exits
0 when the fact holds on this image, 1 when it does not.
"""
import json
import sys
import time
import uuid

sys.path.insert(0, "/app/deploy")
import support  # noqa: E402  (the repository's deploy helpers)

RUN = uuid.uuid4().hex[:8]


def finish(holds: bool, observed: str) -> None:
    print(("HOLDS: " if holds else "DOES NOT HOLD: ") + observed)
    sys.exit(0 if holds else 1)


def bucket_with_queue(versioned: bool = True, kms: bool = True):
    """A bucket whose object events go to a queue. Returns (bucket, queue_url)."""
    name = f"probe-{RUN}"
    key_arn = support.ensure_kms_alias("alias/probe-content") if kms else None
    support.ensure_bucket(name, versioned=versioned, kms_key=key_arn)
    url, arn, _ = support.ensure_queue(f"probe-{RUN}", {})
    support.allow_queue_sender(url, arn, "s3.amazonaws.com", f"arn:aws:s3:::{name}")
    support.ensure_bucket_notification(name, {"QueueConfigurations": [
        {"QueueArn": arn, "Events": ["s3:ObjectCreated:*", "s3:ObjectRemoved:*"]}]})
    return name, url


def s3_events(queue_url: str, wanted: int, timeout: float = 20) -> list[dict]:
    sqs, records, deadline = support.client("sqs"), [], time.time() + timeout
    while len(records) < wanted and time.time() < deadline:
        for message in sqs.receive_message(QueueUrl=queue_url, MaxNumberOfMessages=10, WaitTimeSeconds=1).get("Messages", []):
            records += json.loads(message["Body"]).get("Records", [])
            sqs.delete_message(QueueUrl=queue_url, ReceiptHandle=message["ReceiptHandle"])
    return records


def lambda_role() -> str:
    return support.ensure_role("probe-lambda-role", support.LAMBDA_TRUST)


def function(name: str, source: str) -> str:
    return support.ensure_function(name, role_arn=lambda_role(), runtime="python3.11", handler="handler.handler",
                                   code=support._zip([("handler.py", source.encode())]),
                                   environment={"AWS_ENDPOINT_URL": support.FUNCTION_ENDPOINT})


def machine(name: str, definition: dict) -> str:
    role = support.ensure_role("probe-machine-role", support.service_trust("states.amazonaws.com"))
    return support.ensure_state_machine(name, definition, role)


def run_execution(machine_arn: str, name: str, payload: dict, timeout: float = 60) -> dict:
    sfn = support.client("stepfunctions")
    arn = sfn.start_execution(stateMachineArn=machine_arn, name=name, input=json.dumps(payload))["executionArn"]
    deadline = time.time() + timeout
    while True:
        described = sfn.describe_execution(executionArn=arn)
        if described["status"] != "RUNNING" or time.time() > deadline:
            return described
        time.sleep(0.3)
