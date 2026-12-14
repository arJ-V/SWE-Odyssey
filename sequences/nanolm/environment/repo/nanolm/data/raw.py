"""Raw drops in the store: ``raw/<source>/<date>/`` with ``manifest.json`` and ``part-NNNN.jsonl`` parts
(a drop may carry other files beside them, which its manifest names).

A drop is what a source delivered, as delivered. Nothing in nanolm writes or edits ``raw/``.
"""

from __future__ import annotations

import json
from typing import Iterator

from nanolm.registry import store as store_mod


def drops(source: str | None = None, store=None) -> list[str]:
    """Drop prefixes (``raw/<source>/<date>/``), sorted."""
    store = store or store_mod.default()
    prefixes = set()
    for obj in store.list(f"raw/{source}/" if source else "raw/"):
        parts = obj["key"].split("/")
        if len(parts) >= 4:
            prefixes.add("/".join(parts[:3]) + "/")
    return sorted(prefixes)


def normalise_prefix(prefix: str) -> str:
    prefix = prefix.strip()
    if not prefix.startswith("raw/"):
        prefix = "raw/" + prefix
    return prefix if prefix.endswith("/") or prefix.endswith(".jsonl") else prefix + "/"


def manifest(prefix: str, store=None) -> dict:
    store = store or store_mod.default()
    prefix = normalise_prefix(prefix)
    return store.get_json(prefix + "manifest.json")


def parts(prefix: str, store=None) -> list[str]:
    store = store or store_mod.default()
    prefix = normalise_prefix(prefix)
    if prefix.endswith(".jsonl"):
        return [prefix]
    return sorted(o["key"] for o in store.list(prefix)
                  if o["key"].rsplit("/", 1)[-1].startswith("part-") and o["key"].endswith(".jsonl"))


def records(prefix: str, store=None) -> Iterator[dict]:
    """Every record of a drop (or of one part), in part then line order."""
    store = store or store_mod.default()
    for key in parts(prefix, store):
        for line in store.get(key).decode("utf-8").splitlines():
            if line.strip():
                yield json.loads(line)
