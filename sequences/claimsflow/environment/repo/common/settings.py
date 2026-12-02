"""Workflow settings, from rules/settings.yaml."""

from __future__ import annotations

from functools import lru_cache

from common import config, yamlish


@lru_cache(maxsize=1)
def settings() -> dict:
    return yamlish.load(config.ROOT / "rules" / "settings.yaml")
