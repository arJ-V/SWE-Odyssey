"""Turning changes to assets into events: mv-webhooks as a consumer of the `assets` stream.

Per tenant in a batch (common/asset_changes.py): its endpoints are read, and a tenant without any is
done (nothing about its assets is read or kept; a disabled endpoint counts, so its events can be
replayed later). The changed records are read together (catalog.py) and each asset's announcement is
decided (decide.py). An event is stored with its announcement, conditionally on the record's version,
then one delivery per endpoint that wants its type is queued and the event is marked fanned out. A
retried batch finds an announced event not yet fanned out and queues its deliveries then, so a
delivery may be queued twice; receivers tell repeats by the event id.
"""

from __future__ import annotations

from collections import Counter

import catalog
import decide
import events
import queueing
from common import asset_changes, webhook_store

# When a stream record carries no time (ApproximateCreationDateTime), its change is taken to be at
# most this old when the batch is handled.
FALLBACK_LAG_SEC = 300


def change_times(event: dict) -> dict[str, float]:
    """The stream's time of each record in the batch (ApproximateCreationDateTime), by sequence number."""
    found = {}
    for record in event.get("Records") or []:
        body = record.get("dynamodb") or {}
        at = body.get("ApproximateCreationDateTime")
        if body.get("SequenceNumber") and isinstance(at, (int, float)):
            found[str(body["SequenceNumber"])] = float(at)
    return found


def first_changes(group: list[asset_changes.Change], times: dict[str, float],
                  fallback: float) -> dict[str, float]:
    """The time of each asset's first change in the group (`fallback` for a record without one)."""
    first: dict[str, float] = {}
    for change in group:
        at = times.get(change.sequence, fallback)
        first[change.asset_id] = min(first.get(change.asset_id, at), at)
    return first


def fan_out(tenant_id: str, event: dict, endpoints: list[dict]) -> int:
    targets = [e["endpoint_id"] for e in endpoints
               if e.get("status") == webhook_store.ENABLED and events.wanted_by(e, event["type"])]
    queued = queueing.send(tenant_id, event["event_id"], targets) if targets else 0
    webhook_store.fanned_out(tenant_id, event["event_id"], targets)
    return queued


def finish(tenant_id: str, mark: dict, endpoints: list[dict]) -> bool:
    """Queue the deliveries of an announced event that a stopped run did not finish."""
    stored = webhook_store.event(tenant_id, mark["event_id"])
    if stored is None or stored.get("fanned_out"):
        return False
    fan_out(tenant_id, stored, endpoints)
    return True


def act(tenant_id: str, group: list[asset_changes.Change], times: dict[str, float], at: float) -> dict:
    endpoints = webhook_store.endpoints(tenant_id)
    if not endpoints:
        return {"no_endpoints": len(group)}
    asset_ids = asset_changes.asset_ids(group)
    removed = {c.asset_id for c in group if c.event == "REMOVE"}
    records = catalog.records(tenant_id, asset_ids)
    first = first_changes(group, times, at - FALLBACK_LAG_SEC)
    counts: Counter = Counter()
    for asset_id in asset_ids:
        record = records.get(asset_id)
        if record is None and asset_id not in removed:
            counts["not_found"] += 1         # its REMOVE comes in a later batch
            continue
        history = webhook_store.history(tenant_id, asset_id)
        version = record.get("version") if record else None
        entry = webhook_store.history_entry(asset_id, version)
        done = [mark for mark in history if mark["entry"] == entry]
        if done:
            counts["finished" if finish(tenant_id, done[0], endpoints) else "seen"] += 1
            continue
        kind = decide.announcement(record, history, decide.fresh(record, first.get(asset_id)))
        if kind is None:
            counts["nothing"] += 1
            continue
        event = events.build(kind, tenant_id, record, asset_id=asset_id)
        if not webhook_store.record_event(tenant_id, event, version):
            counts["seen"] += 1
            continue
        fan_out(tenant_id, event, endpoints)
        counts[kind] += 1
    return dict(counts)


def handle(event: dict, *, now: float | None = None, log=print) -> dict:
    times = change_times(event)
    at = now if now is not None else webhook_store.now()
    answer = asset_changes.handle(event, lambda tenant_id, group: act(tenant_id, group, times, at), log=log)
    if answer.get("outcomes"):
        log("[announce] " + ", ".join(f"{k}={v}" for k, v in sorted(answer["outcomes"].items())))
    return answer
