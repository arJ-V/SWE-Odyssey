"""Alerting: topic fp-alerts, queue fp-alert-events, fp-incident, table incidents, and the alarms
compiled from alerts/*.yaml for every active device."""

import alerts_compiler
import support

ORDER = 90
TOPIC = "fp-alerts"
QUEUE = "fp-alert-events"


def deploy() -> None:
    topic_arn = support.ensure_topic(TOPIC)
    queue_url, queue_arn, _ = support.ensure_queue(QUEUE, {"VisibilityTimeout": "60"})
    support.allow_queue_sender(queue_url, queue_arn, "sns.amazonaws.com", topic_arn)
    support.ensure_subscription(topic_arn, "sqs", queue_arn)
    support.ensure_table("incidents", "alarm", sort="incident_id")
    support.deploy_service("fp-incident", "incident")
    support.ensure_mapping("fp-incident", queue_arn, batch_size=10)
    summary = alerts_compiler.compile_alarms(support.REPO, topic_arn)
    support.log(f"alerts: {summary['rules']} rules x {summary['devices']} active devices: "
                f"{summary['created']} created, {summary['updated']} updated, {summary['unchanged']} unchanged")
