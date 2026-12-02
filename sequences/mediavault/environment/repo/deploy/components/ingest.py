"""Ingest: ingest-queue and its dead-letter queue, the probe, and the relay that feeds the queue
from the ingest bucket's notifications."""

import json

import support

ORDER = 60
BUCKET = "mv-ingest"
QUEUE = "ingest-queue"
DLQ = "ingest-dlq"
PROBE = "mv-probe"
RELAY = "mv-notify"
ENVIRONMENT = {"AWS_ENDPOINT_URL": support.FUNCTION_ENDPOINT}


def deploy():
    _, dlq_arn, _ = support.ensure_queue(DLQ, {"MessageRetentionPeriod": "1209600"})
    _, queue_arn, _ = support.ensure_queue(QUEUE, {
        "VisibilityTimeout": "60",
        "RedrivePolicy": json.dumps({"deadLetterTargetArn": dlq_arn, "maxReceiveCount": 3})})

    probe_role = support.ensure_function_role("mv-probe-role")
    support.ensure_function(
        PROBE, role_arn=probe_role, runtime="python3.11", handler="handler.handler",
        code=support.package_service(support.REPO / "services" / "probe"),
        environment=ENVIRONMENT, timeout=45, memory=256)
    support.ensure_mapping(PROBE, queue_arn, batch_size=5, response_types=["ReportBatchItemFailures"])

    relay_role = support.ensure_function_role("mv-notify-role")
    relay_arn = support.ensure_function(
        RELAY, role_arn=relay_role, runtime="python3.11", handler="handler.handler",
        code=support.package_service(support.REPO / "services" / "notify"),
        environment=dict(ENVIRONMENT, INGEST_QUEUE=QUEUE), timeout=15)
    support.allow_invoke(RELAY, "s3.amazonaws.com", f"arn:aws:s3:::{BUCKET}", "ingest-bucket-events")
    support.ensure_bucket_notification(BUCKET, {"LambdaFunctionConfigurations": [
        {"Id": "uploads", "LambdaFunctionArn": relay_arn, "Events": ["s3:ObjectCreated:*"]}]})
