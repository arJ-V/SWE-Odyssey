"""mv-render: the worker behind the rendition machine.

    {"action": "render", ...}     write one rendition of one asset (one Map iteration)
    {"action": "finalize", ...}   every rendition was written: the asset is ready
    {"action": "fail", ...}       the run failed: the asset is failed
"""

from __future__ import annotations

import handlers
from common import assets, aws, config, drills, keys, storage, tenants

SOURCE_BYTES = 4096


def _source(original_key: str) -> bytes:
    """The leading bytes of the original; the simulated renders need no more."""
    response = aws.s3().get_object(Bucket=config.INGEST_BUCKET, Key=original_key,
                                   Range=f"bytes=0-{SOURCE_BYTES - 1}")
    return response["Body"].read()


def render(event: dict) -> dict:
    profile = event["profile"]
    kind = profile["kind"]
    drills.before_render(drills.tags(config.INGEST_BUCKET, event["original_key"]), kind)
    asset = assets.get(event["tenant_id"], event["asset_id"])
    if asset is None:
        raise LookupError(f"no asset {event['asset_id']}")
    tenant = tenants.get(asset["tenant_id"]) or {"tenant_id": asset["tenant_id"]}
    data = handlers.HANDLERS[profile["handler"]](_source(event["original_key"]), asset, profile.get("params") or {},
                                                 tenant)
    key = keys.rendition_key(asset["tenant_id"], asset["asset_id"], kind, profile["filename"])
    storage.put(profile.get("bucket") or config.RENDITIONS_BUCKET, key, data, tenant=tenant,
                tags={"mv-retention": profile["retention"]})
    assets.set_rendition(asset["tenant_id"], asset["asset_id"], kind, profile["catalog_field"], key, len(data))
    return {"kind": kind, "status": "ok"}


def finalize(event: dict) -> dict:
    asset = assets.get(event["tenant_id"], event["asset_id"])
    if asset is None or asset["state"] != "rendering":
        return {"status": "skipped"}
    sizes = asset.get("rendition_sizes") or {}
    assets.transition(asset, "ready", {"rendered_at": assets.now(), "rendition_bytes": sum(sizes.values())})
    return {"status": "ready"}


def fail(event: dict) -> dict:
    asset = assets.get(event["tenant_id"], event["asset_id"])
    if asset is None or asset["state"] != "rendering":
        return {"status": "skipped"}
    assets.transition(asset, "failed", {"failure_reason": "render_failed"})
    return {"status": "failed"}


ACTIONS = {"render": render, "finalize": finalize, "fail": fail}


def handler(event, context):
    return ACTIONS[event["action"]](event)
