"""Lines of business, from model/lines.yaml."""

from __future__ import annotations

from functools import lru_cache

from common import config, yamlish


@lru_cache(maxsize=1)
def lines() -> dict:
    return yamlish.load(config.ROOT / "model" / "lines.yaml")["lines"]


def line(name: str) -> dict | None:
    return lines().get(name)


def fields(name: str) -> list[str]:
    """The claim fields that belong to a line: the required ones and the ones with fixed choices."""
    spec = line(name) or {}
    return sorted(set(spec.get("required") or []) | set(spec.get("choices") or {}))
