"""Loading a shard set written in format v1 (sets built before 2025-12, and faq's sets)."""

from __future__ import annotations

from nanolm.data import shards_v1
from nanolm.registry import artifacts


def load_docs(manifest: dict, store=None) -> list[dict]:
    docs: list[dict] = []
    for shard in manifest["shards"]:
        docs.extend(shards_v1.read(artifacts.get(shard["sha"], store=store, verify=False)))
    return docs
