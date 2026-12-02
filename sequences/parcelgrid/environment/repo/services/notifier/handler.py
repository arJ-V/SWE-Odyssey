"""pg-notifier: customer notices from status messages (queue `notify-queue`).

One Notice item per message that has a template with `notice: true`.
"""

from __future__ import annotations

from pathlib import Path

from common import envelope, log, timefmt, yamlite
from model.entities import Notice

TEMPLATES = (yamlite.load_file(Path(__file__).resolve().with_name("templates.yaml")) or {}).get("templates") or {}


def handler(event, context):
    written = 0
    for record in event.get("Records", []):
        try:
            message = envelope.parse(record["body"])
        except (ValueError, envelope.EnvelopeError) as exc:
            log.error("unreadable message dropped", error=str(exc), message_id=record.get("messageId"))
            continue
        written += notify(message)
    return {"records": len(event.get("Records", [])), "notices": written}


def notify(message: dict) -> int:
    payload = message["payload"]
    template = TEMPLATES.get(payload.get("legacy_status")) or {}
    if not template.get("notice"):
        return 0
    text = template["text"].format(parcel_id=message["parcel_id"], time=timefmt.clock_utc(message["occurred_at"]))
    Notice.put(parcel_id=message["parcel_id"], event=payload["event"], text=text, occurred_at=message["occurred_at"])
    return 1
