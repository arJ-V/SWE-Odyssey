"""The house tests' failures of the last build, from dbt's run results and the stored failures."""

from __future__ import annotations

import json

import duckdb

from . import warehouse, work

RULES = {"dh_grain": "H3-grain", "dh_no_overlap": "H3-history", "dh_close_reconciles": "H5-close"}


def _money(value) -> str:
    return f"{value:.2f}"


def _line(rule: str, model: str, rows: list[dict]) -> str:
    if rule == "H3-grain":
        keys = [k for k in rows[0] if k != "n_rows"]
        first = sorted(rows, key=lambda r: [str(r[k]) for k in keys])[0]
        shared = sum(int(r["n_rows"]) for r in rows)
        return f"FAIL H3-grain {model}: {shared} rows share a grain key, first ({', '.join(str(first[k]) for k in keys)})"
    if rule == "H3-history":
        first = sorted(rows, key=lambda r: (str(r["period_key"]), str(r["valid_from"])))[0]
        return f"FAIL H3-history {model}: {len(rows)} overlapping periods, first {first['period_key']} at {first['valid_from']}"
    first = sorted(rows, key=lambda r: str(r["account_id"]))[0]
    text = (f"FAIL H5-close {model} {first['account_id']}: closed months computed {_money(first['computed'])}, "
            f"signed {_money(first['signed'])}")
    if first["served"] != first["signed"]:
        text += f", served {_money(first['served'])}"
    text += f", adjustment booked {_money(first['booked'])}"
    if len(rows) > 1:
        text += f" ({len(rows) - 1} more account(s))"
    return text


def house_failures() -> list[str]:
    target = work() / "target"
    try:
        results = json.loads((target / "run_results.json").read_text())["results"]
        nodes = json.loads((target / "manifest.json").read_text())["nodes"]
    except (OSError, KeyError, ValueError):
        return []
    failing = [r for r in results if r.get("status") == "fail" and r["unique_id"] in nodes]
    if not failing:
        return []
    out = []
    con = duckdb.connect(str(warehouse()), read_only=True)
    try:
        for result in failing:
            node = nodes[result["unique_id"]]
            rule = RULES.get((node.get("test_metadata") or {}).get("name", ""))
            if not rule:
                continue
            model = (node.get("attached_node") or "").split(".")[-1]
            relation = node.get("relation_name") or f'"{node["schema"]}"."{node["alias"]}"'
            cur = con.execute(f"select * from {relation}")
            names = [d[0] for d in cur.description]
            rows = [dict(zip(names, row)) for row in cur.fetchall()]
            if rows:
                out.append(_line(rule, model, rows))
    finally:
        con.close()
    return sorted(out)
