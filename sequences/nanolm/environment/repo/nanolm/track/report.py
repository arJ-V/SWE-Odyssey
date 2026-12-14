"""The data report: documents per set and per source, and what prep left out (``lmctl data report``)."""

from __future__ import annotations

import json

from nanolm.data import catalog
from nanolm.govern import licences
from nanolm.registry import artifacts, records


def set_lines(name: str) -> list[str]:
    row = records.shard_set(name)
    manifest = json.loads(artifacts.get(row["manifest"]))
    rep = manifest.get("report") or {}
    extra = ", ".join(f"{k} {v}" for k, v in sorted(rep.items()))
    return [f"{name:12s} {row['kind']:7s} v{row['format']} {row['tokenizer']:7s} {row['n_docs']:6d} docs"
            + (f"  ({extra})" if extra else "")]


def render(name: str | None = None) -> str:
    if name:
        return "\n".join(set_lines(name))
    lines = ["# Data report", "", "## Sources"]
    for src, decl in sorted(catalog.sources().items()):
        sets = records.shard_sets(src)
        lines.append(f"- {src}: adapter {decl['adapter']}, licence {licences.describe(decl['licence'])}, "
                     f"{len(sets)} set(s)")
    lines += ["", "## Sets"]
    for row in records.shard_sets():
        lines += set_lines(row["name"])
    return "\n".join(lines)
