"""record: give the release record its final status and announce the release."""

from __future__ import annotations

from common import events
from pipeline import records


def run(ctx) -> dict:
    record = records.get(ctx.service, ctx.release_id)
    record.update(
        status="succeeded", version=ctx.version, previous_version=ctx.previous_version,
        code_sha256=ctx.artifact.sha256, config_hash=ctx.config_hash, artifact=ctx.artifact.key,
        finished_at=records.utcnow())
    records.put(record)
    events.publish(ctx.settings.event_bus, "ReleaseChanged", {
        "service": ctx.service, "release_id": ctx.release_id, "status": "succeeded",
        "version": ctx.version, "release_number": ctx.manifest.release_number})
    return {"status": "succeeded"}


def rollback(ctx) -> None:
    """Nothing runs after this stage, so it is never rolled back."""
