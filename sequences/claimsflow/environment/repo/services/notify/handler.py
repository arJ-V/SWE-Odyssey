"""cf-notify: last step of the workflow. Tells the claimant what was decided."""

from __future__ import annotations

import json

from common import config, drill


def handler(event, context):
    drill.check("notify")
    if "denial" in event:
        message = {"claim_id": event["claim_id"], "outcome": "denied", "reason": event["denial"].get("reason")}
    else:
        message = {"claim_id": event["claim_id"], "outcome": "approved"}
    topic = f"arn:aws:sns:{config.REGION}:{config.ACCOUNT}:{config.NOTIFY_TOPIC}"
    config.client("sns").publish(TopicArn=topic, Message=json.dumps(message), Subject=f"Claim {event['claim_id']}")
    return message
