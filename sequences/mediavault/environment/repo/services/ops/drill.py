"""Set or clear the drill tags on an asset's original (docs/runbooks/drills.md)."""

from __future__ import annotations

from common import assets, aws, config


def run(event: dict) -> dict:
    asset = assets.find(event["asset_id"])
    if asset is None:
        raise LookupError(f"no asset {event['asset_id']}")
    tags = event.get("tags") or {}
    if not all(isinstance(k, str) and k.startswith("mv-") and isinstance(v, str) for k, v in tags.items()):
        raise ValueError("tags must map mv-* names to strings")
    aws.s3().put_object_tagging(Bucket=config.INGEST_BUCKET, Key=asset["original_key"],
                                Tagging={"TagSet": [{"Key": k, "Value": v} for k, v in sorted(tags.items())]})
    return {"asset_id": asset["asset_id"], "tags": tags}
