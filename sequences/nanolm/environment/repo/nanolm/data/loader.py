"""Loading shard sets into memory: the manifest, then every shard, by the set's format.

``load(name)`` gives the set's documents in manifest order. The format comes from the manifest;
format v1 sets go through :mod:`nanolm.data.loader_v1`.
"""

from __future__ import annotations

import dataclasses
import json
from functools import lru_cache

from nanolm.data import loader_v1, shards_v2
from nanolm.registry import artifacts, records


class FormatError(ValueError):
    pass


@dataclasses.dataclass
class ShardSet:
    name: str
    manifest: dict
    docs: list[dict]

    @property
    def keys(self) -> list[str]:
        return [d["key"] for d in self.docs]


def manifest_of(name: str) -> dict:
    return json.loads(artifacts.get(records.shard_set(name)["manifest"]))


def load_manifest(manifest: dict, store=None) -> list[dict]:
    fmt = manifest.get("format")
    if fmt == 1:
        return loader_v1.load_docs(manifest, store)
    if fmt == 2:
        docs: list[dict] = []
        for shard in manifest["shards"]:
            docs.extend(shards_v2.read(artifacts.get(shard["sha"], store=store, verify=False)))
        return docs
    raise FormatError(f"shard set {manifest.get('set')}: unknown format {fmt}")


@lru_cache(maxsize=16)
def load(name: str) -> ShardSet:
    row = records.shard_set(name)
    manifest = json.loads(artifacts.get(row["manifest"]))
    return ShardSet(name, manifest, load_manifest(manifest))


def load_dir(path) -> ShardSet:
    """A trial build's directory (``lmctl data build --out``): manifest.json and shards named by sha256."""
    from pathlib import Path
    from nanolm.data import shards_v1
    path = Path(path)
    manifest = json.loads((path / "manifest.json").read_text())
    reader = {1: shards_v1, 2: shards_v2}.get(manifest.get("format"))
    if reader is None:
        raise FormatError(f"{path}: unknown format {manifest.get('format')}")
    docs: list[dict] = []
    for shard in manifest["shards"]:
        docs.extend(reader.read((path / shard["sha"]).read_bytes()))
    return ShardSet(manifest.get("set", path.name), manifest, docs)


def load_by_manifest(sha: str) -> ShardSet:
    manifest = json.loads(artifacts.get(sha))
    return ShardSet(manifest.get("set", sha[:12]), manifest, load_manifest(manifest))
