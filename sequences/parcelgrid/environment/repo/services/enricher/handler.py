"""pg-enricher: scanner events from the `scan-events` stream become parcel history and state.

For every record: decode the envelope, check the transition it implies against the status graph,
append the event to the parcel's history and update the parcel's state. An event the graph does
not allow is sent to quarantine and not stored (docs/adr/0003-status-graph.md).
"""

from __future__ import annotations

import base64

import quarantine
from common import envelope, log
from model import status_graph
from model.entities import ParcelEvent, ParcelState


def handler(event, context):
    records = event.get("Records", [])
    stored = sum(process(record) for record in records)
    log.info("batch done", records=len(records), stored=stored)
    return {"records": len(records), "stored": stored}


def process(record: dict) -> int:
    scan = envelope.parse(base64.b64decode(record["kinesis"]["data"]))
    current = ParcelState.get(scan["parcel_id"])
    status_now = current["status"] if current else None
    if not status_graph.allows(status_now, scan["type"]):
        quarantine.send("illegal_transition", scan, detail=f"{status_now or 'none'} -> {scan['type']}")
        return 0
    ParcelEvent.put(scan, ingest_seq=record["kinesis"]["sequenceNumber"])
    ParcelState.apply(scan, current)
    return 1
