"""The stream of changes to the `assets` table, as its consumers read it.

The catalog's table has a DynamoDB stream (view type KEYS_ONLY, enabled by the components that
consume it; deploy/components/_assets_stream.py). Each consumer is a function with an event
source mapping on the stream: the search indexer (`mv-indexer`) and the edge cache (`mv-edge`).
They take from a change only *which* asset changed and then act on the catalog as it is now, so
they do not depend on the order of changes or on a change being delivered once. A consumer that
needs to know what changed reads the record and compares it with what it keeps itself; the
stream carries no images to compare.

A batch is handled a tenant at a time (`handle()`): a consumer gets every change of one tenant in
the batch together, so it can read and write for all of them at once. The batch is answered in the
shape Lambda's `ReportBatchItemFailures` expects: when a tenant's changes could not be handled, the
sequence number of that tenant's first record in the batch is reported, and Lambda retries the
batch from there. Tenants handled before it may have later records in the retried part; handling
them again is harmless, because handling is repeatable.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable

SOURCE = "aws:dynamodb"
TABLE_MARK = ":table/assets/stream/"
EVENTS = ("INSERT", "MODIFY", "REMOVE")


@dataclass(frozen=True)
class Change:
    sequence: str
    event: str
    tenant_id: str
    asset_id: str


def is_stream_event(event: dict) -> bool:
    records = event.get("Records") if isinstance(event, dict) else None
    return bool(records) and all(isinstance(r, dict) and r.get("eventSource") == SOURCE for r in records)


def _string(image: dict, name: str) -> str | None:
    value = (image or {}).get(name)
    return value.get("S") if isinstance(value, dict) else None


def changes(event: dict) -> list[Change]:
    """The changes to assets in a stream batch, in stream order. Records of other tables and
    records without an asset's key are skipped."""
    found = []
    for record in event.get("Records") or []:
        if TABLE_MARK not in (record.get("eventSourceARN") or ""):
            continue
        body = record.get("dynamodb") or {}
        keys = body.get("Keys") or {}
        tenant_id, asset_id = _string(keys, "tenant_id"), _string(keys, "asset_id")
        name = record.get("eventName")
        if not tenant_id or not asset_id or name not in EVENTS:
            continue
        found.append(Change(sequence=str(body.get("SequenceNumber") or ""), event=name,
                            tenant_id=tenant_id, asset_id=asset_id))
    return found


def by_tenant(found: Iterable[Change]) -> list[tuple[str, list[Change]]]:
    """The changes grouped per tenant, tenants in the order of their first change."""
    groups: dict[str, list[Change]] = {}
    for change in found:
        groups.setdefault(change.tenant_id, []).append(change)
    return list(groups.items())


def asset_ids(group: list[Change]) -> list[str]:
    """The distinct assets of a group of changes, in the order of their first change."""
    return list(dict.fromkeys(change.asset_id for change in group))


def handle(event: dict, act: Callable[[str, list[Change]], dict], *, log=print) -> dict:
    """Call `act(tenant_id, changes)` once per tenant in the batch, in order, and answer the batch.
    `act` returns counts of what it did ({outcome: n}). The first tenant that fails stops the
    batch: its changes and everything after them are retried."""
    outcomes: dict[str, int] = {}
    for tenant_id, group in by_tenant(changes(event)):
        try:
            counts = act(tenant_id, group) or {}
        except Exception as exc:  # noqa: BLE001 - reported to Lambda, which retries from here
            log(f"[stream] {tenant_id}: {len(group)} change(s): {type(exc).__name__}: {exc}; "
                f"retrying from {group[0].sequence}")
            return {"batchItemFailures": [{"itemIdentifier": group[0].sequence}], "outcomes": outcomes}
        for outcome, count in counts.items():
            outcomes[outcome] = outcomes.get(outcome, 0) + int(count)
    return {"batchItemFailures": [], "outcomes": outcomes}
