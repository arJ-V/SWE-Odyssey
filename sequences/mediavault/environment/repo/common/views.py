"""How an asset record is shown to API clients and operators."""

from __future__ import annotations

from common import profiles

PUBLIC = ("asset_id", "tenant_id", "state", "version", "original_name", "content_type", "media_type",
          "size_bytes", "duration_ms", "created_at", "failure_reason")


def summary(asset: dict) -> dict:
    view = {name: asset[name] for name in PUBLIC if name in asset}
    view["renditions"] = sorted(kind for kind, profile in profiles.load_all().items()
                                if asset.get(profile["catalog_field"]))
    return view
