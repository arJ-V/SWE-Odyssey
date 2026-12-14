"""H5 Month-end close (ADR 0005)."""

from __future__ import annotations

import re

from ..report import Finding
from . import Context, line_of

CLOSE = re.compile(r"^int_[a-z0-9_]+__close$")


def check(ctx: Context) -> list[Finding]:
    out: list[Finding] = []
    m, cfg = ctx.manifest, ctx.cfg
    models = {n["unique_id"]: n for n in m.models()}
    staging = {uid for uid, n in models.items()
               if n["name"].startswith(cfg.close_staging_prefix) and n["name"] not in cfg.close_calendar}
    closes = {uid for uid, n in models.items() if CLOSE.match(n["name"])}
    memo: dict[tuple[str, str], bool] = {}

    def reconciles(uid: str, close: str) -> bool:
        for t in m.tests_on(uid):
            if (t.get("test_metadata") or {}).get("name") == "dh_close_reconciles" and \
                    close in t.get("depends_on", {}).get("nodes", []):
                return True
        return False

    def covered(uid: str, close: str, path: tuple = ()) -> bool:
        key = (uid, close)
        if key in memo:
            return memo[key]
        if reconciles(uid, close):
            memo[key] = True
            return True
        kids = [k for k in m.children(uid) if k in models and k not in path]
        memo[key] = bool(kids) and all(covered(k, close, path + (uid,)) for k in kids)
        return memo[key]

    for uid, node in models.items():
        name, path, raw = node["name"], node["original_file_path"], ctx.raw(node)
        deps = [d for d in node.get("depends_on", {}).get("nodes", []) if d in models]
        for dep in deps:
            dname = models[dep]["name"]
            if dep in staging and uid not in closes:
                out.append(Finding("H5-close", path, line_of(raw, rf"ref\s*\(\s*['\"]{re.escape(dname)}['\"]"),
                                   f"ref('{dname}')", "close files are read only by int_*__close models", subject=name))
            if dep in closes and not covered(uid, dep):
                out.append(Finding("H5-close", path, 0, "", f"reads {dname} without a dh_close_reconciles test",
                                   subject=name))
    return out
