"""What the collector does with a batch from the audit stream (docs/runbooks/ingestion.md).

A batch is a list of records, each {"seq": <stream sequence number>, "arrival": <epoch seconds>,
"event": <the event>}. Events that do not conform to the taxonomy are set aside in quarantine;
the rest are written to the lake, one part per tenant, and copied to the legacy bucket.
"""

from __future__ import annotations

from common import legacy, partition, taxonomy, tokens
from common.timeutil import format_ts, from_epoch, normalize_ts


def check(event) -> str | None:
    """Why the collector refuses this event, or None when it is acceptable."""
    if not isinstance(event, dict):
        return "not an object"
    for name in ("id", "ts", "tenant", "type"):
        if not isinstance(event.get(name), str) or not event[name]:
            return f"missing {name}"
    if not isinstance(event.get("fields"), dict):
        return "missing fields"
    spec = taxonomy.get(event["type"])
    if spec is None:
        return f"type {event['type']} is not in the taxonomy"
    try:
        event["ts"] = normalize_ts(event["ts"])
    except ValueError:
        return "ts is not a timestamp"
    missing = [name for name in spec.required if event["fields"].get(name) is None]
    if missing:
        return f"missing field(s) {', '.join(missing)}"
    undeclared = sorted(set(event["fields"]) - set(spec.fields))
    if undeclared:
        return f"undeclared field(s) {', '.join(undeclared)}"
    clear = [name for name in spec.tokenized if name in event["fields"] and not tokens.is_token(event["fields"][name])]
    if clear:
        return f"personal field(s) not tokenized: {', '.join(clear)}"
    return None


def store(tenant: str, dt: str, events: list[dict]) -> dict:
    """Write one part and its legacy copy."""
    slot = partition.next_slot(tenant, dt)
    legacy.copy(tenant, dt, slot.number, events)
    return partition.write(slot, events)


def process(records: list[dict], *, shard: str) -> dict:
    accepted, refused = [], []
    for record in records:
        reason = check(record["event"])
        if reason is None:
            accepted.append(record)
        else:
            refused.append(dict(record["event"] if isinstance(record["event"], dict) else {"raw": record["event"]},
                                _refused=reason, _seq=record["seq"]))
    summary = {"records": len(records), "quarantined": len(refused), "parts": []}
    if refused:
        summary["quarantine_key"] = partition.quarantine(f"{shard}-{records[0]['seq']}", refused)
    if not accepted:
        return summary
    # The batch is filed under the date it is processed: the arrival time of its last record.
    dt = format_ts(from_epoch(max(record["arrival"] for record in accepted)))[:10]
    by_tenant: dict[str, list[dict]] = {}
    for record in accepted:
        by_tenant.setdefault(record["event"]["tenant"], []).append(record["event"])
    for tenant in sorted(by_tenant):
        entry = store(tenant, dt, by_tenant[tenant])
        summary["parts"].append({"tenant": tenant, "dt": dt, "part": entry["part"], "count": entry["count"]})
    return summary
