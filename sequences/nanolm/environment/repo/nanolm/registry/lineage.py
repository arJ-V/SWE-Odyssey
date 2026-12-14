"""Lineage: what a checkpoint was made from (ADR 0002).

A checkpoint's lineage is the checkpoint it was initialised from or derived from (recursively),
the shard sets its run read (every set its mixture names, at any weight, in any version of the
mixture's row, or the dialog set of an SFT run) and the tokenizers involved.
"""

from __future__ import annotations

from functools import lru_cache

from nanolm.registry import db, records


def _mixture_sets(name: str, conn=None) -> set[str]:
    sets = set(records.mixture(name, conn)["spec"])
    for audit in records.mixture_history(name, conn):
        for version in (audit.get("old"), audit.get("new")):
            if version and isinstance(version.get("spec"), dict):
                sets |= set(version["spec"])
    return sets


def run_sets(run_name: str, conn=None) -> set[str]:
    run = records.run(run_name, conn)
    sets: set[str] = set()
    if run["mixture"]:
        sets |= _mixture_sets(run["mixture"], conn)
    if run["data"]:
        sets.add(run["data"])
    return sets


def of_checkpoint(name: str, conn=None) -> dict:
    """{"checkpoints": [...], "runs": [...], "sets": [...], "tokenizers": [...]} for one checkpoint."""
    seen_ckpts: list[str] = []
    runs: set[str] = set()
    sets: set[str] = set()
    tokenizers: set[str] = set()
    todo = [records.checkpoint(name, conn)["name"]]
    while todo:
        current = todo.pop()
        if current in seen_ckpts:
            continue
        seen_ckpts.append(current)
        ckpt = records.checkpoint(current, conn)
        tokenizers.add(ckpt["tokenizer"])
        if ckpt["parent"]:
            todo.append(ckpt["parent"])
        if ckpt["run"]:
            runs.add(ckpt["run"])
            run = records.run(ckpt["run"], conn)
            sets |= run_sets(ckpt["run"], conn)
            if run["init_from"]:
                todo.append(run["init_from"])
    return {"checkpoints": seen_ckpts, "runs": sorted(runs), "sets": sorted(sets), "tokenizers": sorted(tokenizers)}


def checkpoints_using(set_name: str, conn=None) -> list[str]:
    """Every checkpoint whose lineage includes ``set_name``."""
    names = [r["name"] for r in db.query("SELECT name FROM lm.checkpoints ORDER BY name", conn=conn)]
    return [n for n in names if set_name in of_checkpoint(n, conn)["sets"]]
