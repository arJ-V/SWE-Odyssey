"""H1-hook: hooks change no stored rows (ADR 0008).

Changes to relations that hold production rows ship as numbered release steps, applied once and recorded
in the ledger. A hook runs on every build instead, so the project may have no on-run-start or on-run-end,
and a model's pre_hook or post_hook (from config(), the model's YAML or dbt_project.yml) may only set or
analyze.
"""

from __future__ import annotations

import re

from ..report import Finding
from . import Context

VERBS = ("insert", "update", "delete", "merge", "drop", "alter", "create", "truncate", "copy", "attach", "detach")
VERB = re.compile(r"\b(" + "|".join(VERBS) + r")\b", re.I)
COMMENT = re.compile(r"--[^\n]*|/\*.*?\*/", re.S)


def _sql(hook) -> str:
    if isinstance(hook, dict):
        return str(hook.get("sql") or "")
    return str(hook or "")


def check(ctx: Context) -> list[Finding]:
    out: list[Finding] = []
    m = ctx.manifest
    for node in m.nodes.values():
        if node.get("resource_type") == "operation" and node.get("package_name") == m.name:
            when = "on-run-end" if "on-run-end" in node.get("unique_id", "") else "on-run-start"
            out.append(Finding("H1-hook", "dbt_project.yml", 0, when,
                               f"the project runs a hook ({when}); changes to stored rows ship as release steps (ADR 0008)",
                               subject=when))
    for node in m.models():
        config = node.get("config") or {}
        for key in ("pre-hook", "post-hook"):
            for hook in config.get(key) or []:
                text = COMMENT.sub(" ", _sql(hook))
                hit = VERB.search(text)
                if hit:
                    out.append(Finding("H1-hook", node["original_file_path"], 0, node["name"],
                                       f"{node['name']} runs {hit.group(1).lower()} in a hook; changes to stored rows ship "
                                       "as release steps (ADR 0008)", subject=node["name"]))
    return out
