"""The delivery queue: one message per event and endpoint, and how long a failed one waits.

A message is a pointer, never the event: `{"tenant_id", "event_id", "endpoint_id"}`. The event's
body and the endpoint's address and secret are read when the message is handled, so a message that
waits hours delivers to the endpoint as it is then, and a deleted endpoint receives nothing.

The queue (`webhook-deliveries`, deploy/components/webhooks.py) hands a message to mv-webhooks up to
MAX_ATTEMPTS times; after the last failed attempt SQS moves it to `webhook-dlq`. Between attempts the
message is hidden for BACKOFF_SEC[attempt - 1] seconds, with up to a tenth more at random so that a
receiver that was down for everyone is not retried by everyone at the same second.
"""

from __future__ import annotations

import json
import os
import random

from common import aws

QUEUE = os.environ.get("DELIVERY_QUEUE", "webhook-deliveries")
DEAD_LETTERS = os.environ.get("DEAD_LETTER_QUEUE", "webhook-dlq")
MAX_ATTEMPTS = int(os.environ.get("MAX_ATTEMPTS", "8"))
# Seconds before attempt 2, 3, ...: about 11 hours from the first attempt to the last.
BACKOFF_SEC = (20, 90, 600, 1800, 5400, 10800, 21600)
# SQS hides a message for at most 12 hours.
MAX_HIDDEN_SEC = 43200
SEND_BATCH = 10


_urls: dict[str, str] = {}


class QueueError(Exception):
    """SQS refused some of the messages."""


def url(name: str) -> str:
    if name not in _urls:
        _urls[name] = aws.queue_url(name)
    return _urls[name]


def message(tenant_id: str, event_id: str, endpoint_id: str) -> str:
    return json.dumps({"tenant_id": tenant_id, "event_id": event_id, "endpoint_id": endpoint_id},
                      separators=(",", ":"), sort_keys=True)


def parse(body: str) -> dict | None:
    try:
        found = json.loads(body)
    except ValueError:
        return None
    if not isinstance(found, dict) or not all(isinstance(found.get(k), str) and found.get(k)
                                              for k in ("tenant_id", "event_id", "endpoint_id")):
        return None
    return found


def send(tenant_id: str, event_id: str, endpoint_ids: list[str]) -> int:
    """Queue one delivery of the event per endpoint. Raises QueueError when any is refused."""
    queue_url = url(QUEUE)
    sqs = aws.client("sqs")
    sent = 0
    for start in range(0, len(endpoint_ids), SEND_BATCH):
        part = endpoint_ids[start:start + SEND_BATCH]
        entries = [{"Id": str(i), "MessageBody": message(tenant_id, event_id, endpoint_id)}
                   for i, endpoint_id in enumerate(part)]
        answer = sqs.send_message_batch(QueueUrl=queue_url, Entries=entries)
        if answer.get("Failed"):
            reasons = sorted({f.get("Code", "?") for f in answer["Failed"]})
            raise QueueError(f"{len(answer['Failed'])} of {len(entries)} deliveries of {event_id} not queued: "
                             + ", ".join(reasons))
        sent += len(entries)
    return sent


def backoff(attempt: int, rng: random.Random | None = None) -> int:
    """Seconds to hide a message after its `attempt`-th attempt failed."""
    base = BACKOFF_SEC[min(max(attempt, 1), len(BACKOFF_SEC)) - 1]
    jitter = (rng or random).randint(0, base // 10)
    return min(base + jitter, MAX_HIDDEN_SEC)


def hide(receipt_handle: str, seconds: int) -> None:
    aws.client("sqs").change_message_visibility(QueueUrl=url(QUEUE), ReceiptHandle=receipt_handle,
                                                VisibilityTimeout=int(seconds))


def depth(name: str) -> dict:
    names = ["ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible",
             "ApproximateNumberOfMessagesDelayed"]
    found = aws.client("sqs").get_queue_attributes(QueueUrl=url(name), AttributeNames=names).get("Attributes", {})
    return {"waiting": int(found.get(names[0], 0)), "in_flight": int(found.get(names[1], 0)),
            "delayed": int(found.get(names[2], 0))}
