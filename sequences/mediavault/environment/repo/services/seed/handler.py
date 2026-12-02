"""mv-seed: loads the seed library (plan.py) into a new environment.

Writes tenants, originals, renditions and catalog records as the pipeline would have left them.
It runs once: when the tenants are already there it changes nothing.
"""

from __future__ import annotations

import hashlib
import time
from concurrent.futures import ThreadPoolExecutor

import plan
from common import assets, aws, config, keys, profiles, tenants


def _put(bucket: str, key: str, data: bytes, content_type: str) -> None:
    aws.s3().put_object(Bucket=bucket, Key=key, Body=data, ContentType=content_type)


def _seed_asset(entry: dict, now: int) -> tuple[str, int]:
    tenant_id, asset_id = entry["tenant_id"], entry["asset_id"]
    original = plan.blob(f"{tenant_id}/{entry['label']}", entry["size_bytes"])
    original_key = keys.original_key(tenant_id, asset_id, entry["filename"])
    _put(config.INGEST_BUCKET, original_key, original, entry["content_type"])
    created = now - entry["age_sec"]
    record = {
        "tenant_id": tenant_id, "asset_id": asset_id, "state": entry["state"],
        "original_name": entry["filename"], "original_key": original_key,
        "content_type": entry["content_type"], "media_type": entry["media_type"],
        "size_bytes": len(original), "declared_size": len(original),
        "sha256": hashlib.sha256(original).hexdigest(),
        "duration_ms": 1000 + len(original) % 59000 if entry["media_type"] in ("video", "audio") else None,
        "metadata": entry["metadata"], "rendition_sizes": {},
        "created_at": created, "probed_at": created + 4, "updated_at": created + 5,
    }
    used = len(original)
    if entry["state"] == "ready":
        for profile in profiles.applicable(entry["media_type"]):
            kind = profile["kind"]
            size = plan.RENDITION_BYTES.get(kind, plan.DEFAULT_RENDITION_BYTES)
            data = f"MVSEED:{kind}:{asset_id}\n".encode() + plan.blob(f"{asset_id}/{kind}", size)
            key = keys.rendition_key(tenant_id, asset_id, kind, profile["filename"])
            _put(profile.get("bucket") or config.RENDITIONS_BUCKET, key, data, "application/octet-stream")
            record[profile["catalog_field"]] = key
            record["rendition_sizes"][kind] = len(data)
        record.update(version=4, rendered_at=created + 9, updated_at=created + 9,
                      rendition_bytes=sum(record["rendition_sizes"].values()))
        used += record["rendition_bytes"]
    else:
        record.update(version=3)
    assets.put_record(record)
    return tenant_id, used


def handler(event, context):
    started = time.time()
    if all(tenants.get(t["tenant_id"]) for t in plan.TENANTS):
        return {"seeded": False, "reason": "the seed tenants already exist"}
    now = int(started)
    entries = plan.assets()
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda entry: _seed_asset(entry, now), entries))
    used: dict[str, int] = {}
    for tenant_id, size in results:
        used[tenant_id] = used.get(tenant_id, 0) + size
    for tenant in plan.TENANTS:
        tenants.put(dict(tenant, used_bytes=used.get(tenant["tenant_id"], 0), created_at=now - 400 * plan.DAY,
                         seeded_at=now))
    states: dict[str, int] = {}
    for entry in entries:
        states[entry["state"]] = states.get(entry["state"], 0) + 1
    return {"seeded": True, "tenants": len(plan.TENANTS), "assets": states,
            "seconds": round(time.time() - started, 1)}
