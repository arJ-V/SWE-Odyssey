"""H3 Grain and contracts (ADR 0003)."""

from __future__ import annotations

import re

from ..manifest import meta
from ..report import Finding
from . import Context, grain

INSTANT = re.compile(r"(_at_utc|^valid_from|^valid_to)$")
PERIOD = re.compile(r"^(month|week|week_start|period_start|day)$|_month$")


def norm(t: str | None) -> str:
    return re.sub(r"\s+", "", (t or "").lower())


def contracted(node: dict) -> bool:
    path = node["original_file_path"]
    return path.startswith("models/marts/finance/") or node["name"].startswith("fct_")


def check(ctx: Context) -> list[Finding]:
    out: list[Finding] = []
    m = ctx.manifest
    for node in m.models():
        path, name, yml = node["original_file_path"], node["name"], ctx.yml(node)
        g = grain(node)
        tests = m.tests_on(node["unique_id"])
        if not g:
            out.append(Finding("H3-grain", path, 0, "", "no grain declared", subject=name))
        else:
            grains = [t for t in tests if (t.get("test_metadata") or {}).get("name") == "dh_grain"]
            if not grains:
                out.append(Finding("H3-test", yml, 0, name, f"grain [{', '.join(g)}] has no dh_grain test", subject=name))
            for t in grains:
                cols = (t["test_metadata"].get("kwargs") or {}).get("columns")
                cols = list(cols) if isinstance(cols, (list, tuple)) else [cols]
                if sorted(map(str, cols)) != sorted(map(str, g)):
                    out.append(Finding("H3-test", yml, 0, name, f"dh_grain on [{', '.join(map(str, cols))}] is not the "
                                       f"declared grain [{', '.join(g)}]", subject=name))
                if str(t["config"].get("severity", "")).lower() != "error":
                    out.append(Finding("H3-test", yml, 0, name, f"dh_grain has severity {t['config'].get('severity')}",
                                       subject=name))
                if t["config"].get("where"):
                    out.append(Finding("H3-test", yml, 0, name, "dh_grain has a where", subject=name))
        cols = node.get("columns", {})
        if "valid_from" in cols and "valid_to" in cols:
            if not any((t.get("test_metadata") or {}).get("name") == "dh_no_overlap" for t in tests):
                out.append(Finding("H3-interval", yml, 0, name, "periods have no dh_no_overlap test", subject=name))
        cfg = node.get("config", {})
        if cfg.get("materialized") == "incremental" and "on_schema_change" not in (node.get("unrendered_config") or {}):
            out.append(Finding("H3-incremental", path, 0, name, "on_schema_change is not set", subject=name))
        if contracted(node):
            if not (cfg.get("contract") or {}).get("enforced"):
                out.append(Finding("H3-contract", yml, 0, name, "contract is not enforced", subject=name))
            for cname, col in cols.items():
                dtype = norm(col.get("data_type"))
                obj = f"{name}.{cname}"
                if not dtype:
                    out.append(Finding("H3-contract", yml, 0, obj, "column has no data_type", subject=name))
                elif cname.endswith("_usd") and dtype != "decimal(18,2)":
                    out.append(Finding("H3-contract", yml, 0, obj, f"money column is {dtype}, not decimal(18,2)", subject=name))
                elif INSTANT.search(cname) and dtype != "timestamp":
                    out.append(Finding("H3-contract", yml, 0, obj, f"instant is {dtype}, not timestamp", subject=name))
                elif PERIOD.search(cname) and dtype != "date":
                    out.append(Finding("H3-contract", yml, 0, obj, f"period is {dtype}, not date", subject=name))
    return out
