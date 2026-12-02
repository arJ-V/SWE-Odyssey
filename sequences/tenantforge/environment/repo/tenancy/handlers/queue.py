"""queue: the tenant's jobs queue and its dead-letter queue."""

from __future__ import annotations

import json

from common import aws, config
from tenancy import cells, names, sqs_cooldown
from tenancy.handlers import SHARED, entry, is_shared

DLQ_RETENTION_SECONDS = 14 * 24 * 3600


def _arn(url: str) -> str:
    return aws.client("sqs").get_queue_attributes(QueueUrl=url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]


def ensure(tenant: dict) -> dict:
    if is_shared(tenant):
        url = aws.client("sqs").get_queue_url(QueueName=config.SHARED_QUEUE)["QueueUrl"]
        return dict(SHARED, url=url, arn=_arn(url))
    tenant_id, settings = tenant["tenant_id"], cells.settings(tenant["cell"])
    dlq_url = sqs_cooldown.create_queue(names.dlq(tenant_id), {"MessageRetentionPeriod": str(DLQ_RETENTION_SECONDS)})
    dlq_arn = _arn(dlq_url)
    url = sqs_cooldown.create_queue(names.queue(tenant_id), {
        "VisibilityTimeout": settings["visibility-timeout"],
        "RedrivePolicy": json.dumps({"deadLetterTargetArn": dlq_arn,
                                     "maxReceiveCount": int(settings["max-receive-count"])})})
    return {"url": url, "arn": _arn(url), "dlq_url": dlq_url, "dlq_arn": dlq_arn}


def status(tenant: dict) -> dict:
    recorded = entry(tenant, "queue")
    if not recorded:
        return {"state": "unrecorded", "detail": "no queue recorded"}
    if recorded.get("mode") == "shared":
        return {"state": "ok", "detail": "on the shared queue"}
    missing = []
    for label in ("url", "dlq_url"):
        try:
            aws.client("sqs").get_queue_attributes(QueueUrl=recorded[label], AttributeNames=["QueueArn"])
        except Exception as exc:
            if "NonExistentQueue" not in aws.error_code(exc) and aws.error_code(exc) != "QueueDoesNotExist":
                raise
            missing.append(recorded[label].rsplit("/", 1)[-1])
    if missing:
        return {"state": "missing", "detail": "gone: " + ", ".join(missing)}
    return {"state": "ok", "detail": recorded["url"].rsplit("/", 1)[-1]}


def remove(tenant: dict) -> None:
    raise NotImplementedError("offboarding is not built yet")
