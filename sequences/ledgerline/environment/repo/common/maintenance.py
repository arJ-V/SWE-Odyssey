"""The maintenance path (ADR-0018), from the caller's side.

Production data is changed by the ledger's own writer, never by hand and never by a tool that
writes the tables itself. A change that moves no money (an annotation, a re-encoding) is a
*maintenance posting*: a posting request of type `maintenance` on ledger.fifo, naming an
`operation` that ll-poster knows (services/poster/maintenance.py) and what it applies to. The
poster applies it like any posting: once per `{merchant_id}:{client_ref}`, recorded in
`transactions` with the operation's result.

Release steps (ADR-0013) and operator tools use submit() and wait().
"""

from __future__ import annotations

import json
import time
import uuid

from common import aws, ledger_read, settings, timeutil

_url: list[str] = []


def request(operation: str, *, merchant_id: str, account_id: str, client_ref: str, **payload) -> dict:
    """A maintenance posting request; `payload` is the operation's own fields."""
    return dict(payload, txn_type="maintenance", operation=operation, txn_ref=f"mnt_{uuid.uuid4().hex[:20]}",
                merchant_id=merchant_id, account_id=account_id, client_ref=client_ref, accepted_at=timeutil.now_iso())


def submit(requests: list[dict]) -> list[str]:
    """Put maintenance requests on the posting queue (grouped by merchant account, like every posting)."""
    if not _url:
        _url.append(settings.queue_url(settings.POSTING_QUEUE))
    sqs = aws.client("sqs")
    for item in requests:
        sqs.send_message(QueueUrl=_url[0], MessageBody=json.dumps(item, separators=(",", ":"), sort_keys=True),
                         MessageGroupId=item["account_id"],
                         MessageDeduplicationId=f"{item['merchant_id']}:{item['client_ref']}"[:128])
    return [item["txn_ref"] for item in requests]


def wait(requests: list[dict], timeout: float = 300) -> dict[str, dict | None]:
    """The transactions row of each request once the poster has applied it (None if not in time).
    A request the poster had already applied earlier (same identity) is answered from its record."""
    from common import idempotency
    deadline = time.monotonic() + timeout
    pending = {item["txn_ref"]: item for item in requests}
    done: dict[str, dict | None] = {}
    while pending and time.monotonic() < deadline:
        for txn_ref, item in list(pending.items()):
            row = ledger_read.transaction(txn_ref)
            if row is None:
                record = idempotency.get(f"{item['merchant_id']}:{item['client_ref']}")
                if record and record.get("txn_ref") != txn_ref:
                    row = ledger_read.transaction(record["txn_ref"])
            if row is not None:
                done[txn_ref] = row
                pending.pop(txn_ref)
        if pending:
            time.sleep(1)
    done.update({txn_ref: None for txn_ref in pending})
    return done
