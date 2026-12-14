"""A tenant to try things with: `t-devbox`, created when missing (docs/runbooks/local-dev.md).

Real tenants are created by account management in the console; this one exists only so that a
developer has somewhere to upload to. It has no contract, no key of its own and no watermark.
"""

from __future__ import annotations

from common import assets, tenants

DEV_TENANT = {"tenant_id": "t-devbox", "name": "Developer sandbox", "plan": "team",
              "quota_bytes": 512 * 1024 * 1024, "used_bytes": 0}


def run(event: dict) -> dict:
    tenant_id = event.get("tenant_id") or DEV_TENANT["tenant_id"]
    if not tenant_id.startswith("t-dev"):
        raise ValueError("development tenants are named t-dev*")
    existing = tenants.get(tenant_id)
    if existing is not None:
        return {"tenant_id": tenant_id, "created": False}
    tenants.put(dict(DEV_TENANT, tenant_id=tenant_id, created_at=assets.now()))
    return {"tenant_id": tenant_id, "created": True}
