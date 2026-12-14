"""mv-probe: turns an upload into a catalog asset and starts its renditions.

Consumes ingest-queue (storage events for the ingest bucket). For each uploaded object it checks
the upload, records what it found on the asset and starts the rendition machine for the profiles
that apply. A message that cannot be processed is reported back to the queue on its own
(partial batch response) and ends in ingest-dlq after three attempts.
"""

from __future__ import annotations

import json

import inspect_media
from common import assets, aws, config, container, drills, keys, profiles, sfn

UPLOAD_EVENTS = ("ObjectCreated:Put",)


def _leading(key: str, head: dict) -> bytes:
    """The object's container header (its first bytes); nothing for an empty object."""
    if not head.get("ContentLength"):
        return b""
    response = aws.s3().get_object(Bucket=config.INGEST_BUCKET, Key=key, Range=f"bytes=0-{container.SIZE - 1}")
    return response["Body"].read()


def process(record: dict) -> str:
    """Handle one storage event record. Returns what was done, for the log."""
    if record.get("eventName") not in UPLOAD_EVENTS:
        return "ignored"
    key = record["s3"]["object"]["key"]
    try:
        parsed = keys.parse(key)
    except keys.BadKey:
        return "ignored"
    if parsed.kind != keys.ORIGINAL:
        return "ignored"

    head = aws.s3().head_object(Bucket=config.INGEST_BUCKET, Key=key)
    finding = inspect_media.inspect(head, _leading(key, head))
    drills.probe_hold(drills.tags(config.INGEST_BUCKET, key))

    asset = assets.get(parsed.tenant_id, parsed.asset_id) or {
        "tenant_id": parsed.tenant_id, "asset_id": parsed.asset_id, "created_at": assets.now()}
    asset.update(
        state="probed", version=1, original_name=parsed.filename, original_key=key,
        content_type=finding["content_type"], media_type=finding["media_type"],
        size_bytes=finding["size_bytes"], duration_ms=finding["duration_ms"], frame_width=finding["width"],
        frame_height=finding["height"], probed_at=assets.now())
    assets.put_record(asset)
    if finding["problem"]:
        assets.transition(asset, "failed", {"failure_reason": finding["problem"]})
        return f"failed: {finding['problem']}"

    wanted = profiles.applicable(asset["media_type"])
    asset = assets.transition(asset, "rendering")
    sfn.start_render(asset, wanted)
    return "rendering"


def handler(event, context):
    failures = []
    for message in event.get("Records", []):
        try:
            body = json.loads(message["body"])
            for record in body.get("Records", []):
                outcome = process(record)
                print(json.dumps({"key": record.get("s3", {}).get("object", {}).get("key"), "outcome": outcome}))
        except Exception as exc:  # noqa: BLE001 - the message goes back to the queue
            print(json.dumps({"message": message.get("messageId"), "error": repr(exc)}))
            failures.append({"itemIdentifier": message["messageId"]})
    return {"batchItemFailures": failures}
