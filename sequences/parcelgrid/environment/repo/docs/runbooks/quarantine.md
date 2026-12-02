# Runbook: the quarantine queue

`quarantine-queue` holds scanner events that pg-enricher refused to store. Messages stay for
14 days. Nothing consumes the queue; operators read it.

```sh
tools/quarantine_peek.py            # print what is there, without removing anything
```

A message says why the event was refused and carries the event:

```json
{"reason": "illegal_transition", "parcel_id": "PG-000123", "detail": "delivered -> in_transit",
 "event": {"v": 1, "type": "in_transit", "...": "..."}, "quarantined_at": "2025-03-10T09:41:09Z"}
```

| Reason | Meaning |
|---|---|
| `illegal_transition` | the status graph has no edge from the parcel's status to the event's (`adr/0003-status-graph.md`) |

What to do with a quarantined event is a judgement call: most are scanner mistakes and are left
to expire. If the parcel's history shows that the event was right and an earlier one was missing,
the scan can be sent again with `tools/emit_scan.py` once the missing event is there.
