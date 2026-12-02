"""ll-poster: takes posting requests off ledger.fifo and posts them to the ledger.

The queue is FIFO with the merchant account as message group, so the requests of one account
arrive in order. Within a batch the groups are independent of each other (a posting never
leaves its merchant account's ledger accounts), so they are worked on side by side, each group
strictly in order. A request that cannot be posted is reported back to SQS for redelivery, and
so is everything behind it in the same group within the batch: the order of a group is never
broken by skipping ahead. After three failed deliveries SQS moves a request to ledger-dlq.fifo.
"""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor

import posting

log = logging.getLogger()
log.setLevel(logging.INFO)

MAX_PARALLEL_GROUPS = 8


def process_group(records: list[dict]) -> list[str]:
    """Post one message group's records in order; the ids of the failed one and of everything after it."""
    for position, record in enumerate(records):
        try:
            request = json.loads(record["body"])
            outcome = posting.process(request)
            log.info("request %s: %s", request.get("txn_ref"), outcome.get("status"))
        except Exception:  # noqa: BLE001 - anything unexpected goes back to the queue
            log.exception("posting failed for message %s", record.get("messageId"))
            return [later["messageId"] for later in records[position:]]
    return []


def lambda_handler(event, context):
    groups: dict[str, list[dict]] = {}
    for record in event.get("Records", []):
        groups.setdefault(record.get("attributes", {}).get("MessageGroupId") or record["messageId"], []).append(record)
    if len(groups) <= 1:
        failed = [message_id for records in groups.values() for message_id in process_group(records)]
    else:
        with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL_GROUPS, len(groups))) as pool:
            failed = [message_id for group_failed in pool.map(process_group, list(groups.values())) for message_id in group_failed]
    return {"batchItemFailures": [{"itemIdentifier": message_id} for message_id in failed]}
