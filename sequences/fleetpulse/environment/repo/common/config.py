"""Managed configuration (docs/adr/0004-managed-configuration.md).

Everything operations can change without a deploy lives in SSM Parameter Store under /fleetpulse/:

    /fleetpulse/config_version             bumped by `fleetctl config publish`
    /fleetpulse/settings/<name>            fleet-wide settings
    /fleetpulse/models/<model>/<name>      per-model values

Functions never call SSM themselves; they ask this module. A tree is cached for config_ttl_sec.
When the cache is older than that, config_version is read: if it is unchanged the cached tree is
kept for another period, otherwise the tree is loaded again.
"""

from __future__ import annotations

import time

from common import aws

ROOT = "/fleetpulse"
VERSION_KEY = f"{ROOT}/config_version"
DEFAULT_TTL_SEC = 15

_cache: dict[str, dict] = {}      # path -> {"values": {...}, "version": str, "checked": float}


def version() -> str:
    return aws.client("ssm").get_parameter(Name=VERSION_KEY)["Parameter"]["Value"]


def _load(path: str) -> dict[str, str]:
    response = aws.client("ssm").get_parameters_by_path(Path=path, Recursive=True)
    prefix = path.rstrip("/") + "/"
    return {p["Name"][len(prefix):]: p["Value"] for p in response["Parameters"]}


def _ttl() -> float:
    cached = _cache.get(f"{ROOT}/settings")
    if cached:
        try:
            return float(cached["values"].get("config_ttl_sec", DEFAULT_TTL_SEC))
        except ValueError:
            pass
    return DEFAULT_TTL_SEC


def tree(path: str) -> dict[str, str]:
    """The parameters under `path` (absolute, e.g. /fleetpulse/settings), keyed by relative name."""
    now = time.monotonic()
    cached = _cache.get(path)
    if cached and now - cached["checked"] < _ttl():
        return cached["values"]
    current = version()
    if cached and cached["version"] == current:
        cached["checked"] = now
        return cached["values"]
    values = _load(path)
    _cache[path] = {"values": values, "version": current, "checked": now}
    return values


def settings() -> dict[str, str]:
    return tree(f"{ROOT}/settings")


def setting_int(name: str, default: int) -> int:
    try:
        return int(settings().get(name, default))
    except ValueError:
        return default


def model(name: str) -> dict[str, str]:
    """Per-model values, e.g. {"label": "...", "enabled": "true", "report_interval_sec": "60"}."""
    return tree(f"{ROOT}/models/{name}")


def forget() -> None:
    """Drop the cache (tests, and the command-line tool after a publish)."""
    _cache.clear()
