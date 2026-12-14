"""The data catalog, data/mixture.yaml (ADR 0004)."""

from __future__ import annotations

import importlib
from functools import lru_cache
from pathlib import Path

import yaml

CATALOG = Path(__file__).resolve().parents[2] / "data" / "mixture.yaml"
REQUIRED = ("adapter", "kind", "key", "licence", "dedupe", "split", "format")


class CatalogError(ValueError):
    pass


@lru_cache(maxsize=None)
def sources() -> dict[str, dict]:
    data = yaml.safe_load(CATALOG.read_text()) or {}
    return {name: dict(decl) for name, decl in (data.get("sources") or {}).items()}


def source(name: str) -> dict:
    try:
        return sources()[name]
    except KeyError:
        raise CatalogError(f"source {name!r} is not declared in data/mixture.yaml") from None


def problems() -> list[str]:
    out = []
    for name, decl in sources().items():
        for field in REQUIRED:
            if field not in decl:
                out.append(f"source {name}: missing {field}")
        split = decl.get("split") or {}
        if not {"salt", "eval_permille"} <= set(split):
            out.append(f"source {name}: split needs salt and eval_permille")
        if "adapter" in decl:
            try:
                adapter(decl["adapter"])
            except ImportError:
                out.append(f"source {name}: no adapter module nanolm.data.adapters.{decl['adapter']}")
    return out


def adapter(name: str):
    return importlib.import_module(f"nanolm.data.adapters.{name}")


def key_for(decl: dict, record: dict) -> str:
    return decl["key"].format(**record)
