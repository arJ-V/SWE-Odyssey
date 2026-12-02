"""Environment parameters (config/params.yaml), packaged with every function.

A parameter is a deployment-time setting of this environment: change the file, deploy.
"""

from __future__ import annotations

from pathlib import Path

from common import yamlite

_ROOT = Path(__file__).resolve().parents[1]
_cache: dict = {}


def load(name: str) -> dict:
    """A file under config/ by its stem, e.g. load("params") or load("subscriptions")."""
    if name not in _cache:
        _cache[name] = yamlite.load_file(_ROOT / "config" / f"{name}.yaml") or {}
    return _cache[name]


def get(key: str):
    params = load("params")
    if key not in params:
        raise KeyError(f"config/params.yaml has no parameter {key!r}")
    return params[key]
