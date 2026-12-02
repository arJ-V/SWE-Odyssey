"""nd-mailer: breaking-news alerts and per-section digests, sent through SES.

Invoked by the newsletter-queue event source mapping with a batch of SQS records (content events
for articles tagged `breaking`), or directly with {"admin": "<operation>", ...}:

    digest          {"section": "..."}: send the section's digest to its subscribers
    digest_preview  {"section": "..."}: what the next digest would contain, without sending
"""

import alerts
import digest
from common import events, log

OPERATIONS = {
    "digest": lambda request: digest.send(request["section"]),
    "digest_preview": lambda request: digest.preview(request["section"]),
}


def handler(event, context):
    if "admin" in event:
        operation = OPERATIONS.get(event["admin"])
        if operation is None:
            raise ValueError(f"unknown admin operation {event['admin']!r}")
        return operation(event)
    sent = 0
    for record in events.records(event):
        sent += alerts.handle(events.parse_record(record))
    log.info("alerts sent", count=sent)
    return {"sent": sent}
