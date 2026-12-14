"""Retention: what the store must keep, and what it may let go (docs/policies/retention.md).

Roots:

* every serving slot's checkpoint;
* every active mixture's shard sets: the mixtures recipes/ names, and the mixture of every
  resumable run;
* every frozen eval set;
* every resumable run (status ``paused`` or ``running``): its checkpoints that kept optimizer state;
* the final checkpoint of every run that is not superseded.

Keeping a checkpoint keeps its lineage: the checkpoint it came from, the shard sets its run read
(their current manifests and shards) and its tokenizer. Tokenizers and run logs are always kept.
Everything else is unneeded: intermediate checkpoints of finished runs, the checkpoints of a run
that is superseded and whose evals are recorded, sets no root reads, scratch artifacts.
"""

from __future__ import annotations

import json

from nanolm.registry import artifacts, db, lineage, records
from nanolm.train import recipes as recipes_mod

RESUMABLE = ("paused", "running")


def active_mixtures() -> set[str]:
    names = set()
    for name in recipes_mod.names():
        recipe = recipes_mod.load(name)
        if recipe.get("mixture"):
            names.add(recipe["mixture"])
    for run in records.runs():
        if run["status"] in RESUMABLE and run["mixture"]:
            names.add(run["mixture"])
    return names


def root_checkpoints() -> dict[str, str]:
    """checkpoint name -> why it is a root."""
    roots: dict[str, str] = {}
    for slot in records.slots():
        if slot["checkpoint"]:
            roots[slot["checkpoint"]] = f"slot {slot['name']}"
    runs = {r["name"]: r for r in records.runs()}
    for ckpt in records.checkpoints():
        run = runs.get(ckpt["run"]) if ckpt["run"] else None
        if run and run["status"] in RESUMABLE and ckpt["has_optimizer"]:
            roots.setdefault(ckpt["name"], f"resumable run {run['name']}")
        if ckpt["name"].endswith("@final") and run and run["status"] != "superseded":
            roots.setdefault(ckpt["name"], f"current result of {run['name']}")
        if run is None and ckpt["parent"]:
            parent = records.checkpoint(ckpt["parent"])
            prun = runs.get(parent["run"]) if parent["run"] else None
            if prun is None or prun["status"] != "superseded":
                roots.setdefault(ckpt["name"], f"derived from {ckpt['parent']}")
    return roots


def set_artifacts(set_name: str) -> set[str]:
    row = records.shard_set(set_name)
    shas = {row["manifest"]}
    manifest = json.loads(artifacts.get(row["manifest"]))
    shas |= {s["sha"] for s in manifest["shards"]}
    return shas


def keep_set() -> dict[str, str]:
    """artifact sha -> why it is kept."""
    keep: dict[str, str] = {}
    sets: dict[str, str] = {}
    for mix in active_mixtures():
        for s in records.mixture(mix)["spec"]:
            sets.setdefault(s, f"active mixture {mix}")
    for ev in records.eval_sets():
        keep[ev["artifact"]] = f"frozen eval set {ev['name']}"
    for name, why in root_checkpoints().items():
        lin = lineage.of_checkpoint(name)
        for c in lin["checkpoints"]:
            keep.setdefault(records.checkpoint(c)["artifact"], f"checkpoint {c} ({why})")
        for s in lin["sets"]:
            sets.setdefault(s, f"lineage of {name}")
    for s, why in sets.items():
        for sha in set_artifacts(s):
            keep.setdefault(sha, f"set {s} ({why})")
    for row in db.query("SELECT sha256 FROM lm.artifacts WHERE kind IN ('tokenizer', 'log')"):
        keep.setdefault(row["sha256"], "always kept")
    return keep


def describe(sha: str, kind: str) -> str:
    if kind == "checkpoint":
        row = db.one("SELECT name FROM lm.checkpoints WHERE artifact = %s ORDER BY name LIMIT 1", (sha,))
        return f"checkpoint {row['name']}" if row else "checkpoint (unregistered)"
    meta = (records_meta(sha) or {})
    if meta.get("set"):
        return f"{kind} of {meta['set']}"
    if meta.get("eval_set"):
        return f"eval set {meta['eval_set']}"
    return kind


def records_meta(sha: str) -> dict | None:
    row = db.one("SELECT meta FROM lm.artifacts WHERE sha256 = %s", (sha,))
    return row["meta"] if row else None


def candidates() -> list[dict]:
    """Artifacts no root needs, largest first."""
    keep = keep_set()
    out = []
    for row in db.query("SELECT sha256, kind, size FROM lm.artifacts ORDER BY size DESC, sha256"):
        if row["sha256"] not in keep:
            out.append({"sha256": row["sha256"], "kind": row["kind"], "size": int(row["size"]),
                        "what": describe(row["sha256"], row["kind"])})
    return out
