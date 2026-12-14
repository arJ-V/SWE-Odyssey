"""Takedowns (docs/policies/takedowns.md).

Legal files a takedown with a target naming the material. Applying it records which documents it
matched; from then on prep leaves those documents out of every set it builds (the ``takedowns``
stage), and the promotion gate and cards read the record.
"""

from __future__ import annotations

import json

from nanolm.data import loader
from nanolm.registry import db, records


def match(target: str, keys: set[str]) -> list[str]:
    """Documents a takedown target names, among ``keys``."""
    target = target.strip()
    return sorted(k for k in keys if k == target)


def all_set_keys() -> dict[str, set[str]]:
    out = {}
    for row in records.shard_sets():
        out[row["name"]] = set(loader.load(row["name"]).keys)
    return out


def apply(job: int, ids: list[str] | None = None, log=print) -> list[dict]:
    """Apply filed takedowns (or the named ones): record what each matched, mark it applied."""
    keys_by_set = all_set_keys()
    every_key = set().union(*keys_by_set.values()) if keys_by_set else set()
    out = []
    for td in records.takedowns():
        if td["status"] != "filed" or (ids and td["id"] not in ids):
            continue
        matched = match(td["target"], every_key)
        where = [{"key": k, "sets": sorted(s for s, keys in keys_by_set.items() if k in keys)} for k in matched]
        db.execute("""UPDATE lm.takedowns SET status = 'applied', applied_by_job = %s, applied_at = platform.now(),
                      matched = %s::jsonb WHERE id = %s""", (job, json.dumps(where), td["id"]))
        log(f"{td['id']}: matched {len(matched)}")
        out.append({"id": td["id"], "matched": len(matched)})
    return out
