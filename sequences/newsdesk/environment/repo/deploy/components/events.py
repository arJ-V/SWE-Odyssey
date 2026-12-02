"""Fan-out: the content-events topic and one queue (with a dead-letter queue) per consumer."""

import json

import yaml

import support
from common import config

ORDER = 20

SUBSCRIPTIONS = support.REPO / "contracts" / "events" / "subscriptions.yaml"

# Per queue: how long a received message stays hidden, and how many receives before the DLQ.
QUEUE_SETTINGS = {
    "render-queue": {"visibility": 60, "max_receives": 5},
    "search-queue": {"visibility": 60, "max_receives": 5},
    "newsletter-queue": {"visibility": 8, "max_receives": 5},
}


def dlq_name(queue: str) -> str:
    return queue.replace("-queue", "-dlq")


def deploy() -> None:
    spec = yaml.safe_load(SUBSCRIPTIONS.read_text())
    topic_arn = support.ensure_topic(spec["topic"])
    for queue, subscription in spec["subscriptions"].items():
        settings = QUEUE_SETTINGS[queue]
        _, dlq_arn, _ = support.ensure_queue(dlq_name(queue), {"MessageRetentionPeriod": "1209600"})
        url, arn, _ = support.ensure_queue(queue, {
            "VisibilityTimeout": str(settings["visibility"]),
            "RedrivePolicy": json.dumps({"deadLetterTargetArn": dlq_arn, "maxReceiveCount": settings["max_receives"]}),
        })
        support.allow_queue_sender(url, arn, "sns.amazonaws.com", topic_arn)
        support.ensure_subscription(topic_arn, "sqs", arn, {
            "RawMessageDelivery": "true" if subscription.get("raw") else "false",
            "FilterPolicy": json.dumps(subscription.get("filter") or {}),
        })
    assert spec["topic"] == config.EVENTS_TOPIC, "subscriptions.yaml names another topic than common/config.py"
