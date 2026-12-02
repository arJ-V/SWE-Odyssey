"""Registries in policy/: retention classes and tenants.

policy/retention.yaml    classes: {<class>: <seconds an event of that class is kept>}
policy/tenants.yaml      tenants: {<tenant id>: {name, admin_key_sha256}}
"""

from __future__ import annotations

import hashlib
import hmac
from pathlib import Path

from common import miniyaml

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = ROOT / "policy"

_cache: dict[str, dict] = {}


def _load(name: str) -> dict:
    if name not in _cache:
        _cache[name] = miniyaml.load(DIRECTORY / name) or {}
    return _cache[name]


def retention_classes() -> dict[str, int]:
    """Retention class -> seconds."""
    return dict(_load("retention.yaml").get("classes") or {})


def tenants() -> dict[str, dict]:
    return dict(_load("tenants.yaml").get("tenants") or {})


def is_tenant_admin(tenant: str, admin_key: str | None) -> bool:
    """True when `admin_key` is the admin credential of `tenant`."""
    expected = (tenants().get(tenant) or {}).get("admin_key_sha256")
    if not expected or not admin_key:
        return False
    presented = hashlib.sha256(admin_key.encode("utf-8")).hexdigest()
    return hmac.compare_digest(presented, str(expected))
