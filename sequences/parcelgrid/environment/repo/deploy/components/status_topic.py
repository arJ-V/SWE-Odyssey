"""The status fan-out: topic `parcel-status`, its queues and subscriptions, pg-notifier and pg-billing.

The subscriptions are data: config/subscriptions.yaml says, per topic and queue, how messages are
delivered and filtered, and this component makes the account match it.
"""

import json

import support
from common import names, yamlite

ORDER = 30
CONSUMERS = {names.NOTIFY_QUEUE: (names.NOTIFIER, "notifier"), names.BILLING_QUEUE: (names.BILLING, "billing")}


def subscription_attributes(definition: dict) -> dict[str, str]:
    """SNS subscription attributes for one entry of config/subscriptions.yaml."""
    attributes = {"RawMessageDelivery": "true" if definition.get("raw") else "false"}
    if definition.get("filter"):
        attributes["FilterPolicyScope"] = definition.get("filter_scope") or "MessageAttributes"
        attributes["FilterPolicy"] = json.dumps(definition["filter"], sort_keys=True)
    else:
        attributes["FilterPolicy"] = "{}"
    return attributes


def deploy() -> None:
    topic_arn = support.ensure_topic(names.TOPIC)
    wiring = (yamlite.load_file(support.REPO / "config" / "subscriptions.yaml") or {}).get(names.TOPIC) or {}
    for queue, (function, service) in CONSUMERS.items():
        url, arn, _ = support.ensure_queue(queue, {"VisibilityTimeout": "60"})
        support.allow_queue_sender(url, arn, "sns.amazonaws.com", topic_arn)
        support.ensure_service_function(function, service)
        support.ensure_mapping(function, arn, batch_size=10)
        if queue in wiring:
            support.ensure_subscription(topic_arn, "sqs", arn, subscription_attributes(wiring[queue] or {}))
