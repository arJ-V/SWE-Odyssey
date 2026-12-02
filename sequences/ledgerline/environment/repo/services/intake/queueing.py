"""Putting posting requests on ledger.fifo."""

from __future__ import annotations

import hashlib
import json
import time
import uuid

from common import aws, settings

_url: list[str] = []


def new_ref(prefix: str) -> str:
    """Our reference for a new transaction, for example cap_5f0c2f0e9a3b4d6c8e1f."""
    return f"{prefix}_{uuid.uuid4().hex[:20]}"


def enqueue(posting: dict, raw_body: str) -> None:
    """Send one posting request. Requests of one merchant account are posted in order."""
    if not _url:
        _url.append(settings.queue_url(settings.POSTING_QUEUE))
    minute = int(time.time() // 60)
    deduplication_id = hashlib.sha256(f"{raw_body}|{minute}".encode()).hexdigest()
    aws.client("sqs").send_message(
        QueueUrl=_url[0],
        MessageBody=json.dumps(posting, separators=(",", ":"), sort_keys=True),
        MessageGroupId=posting["account_id"],
        MessageDeduplicationId=deduplication_id,
    )
