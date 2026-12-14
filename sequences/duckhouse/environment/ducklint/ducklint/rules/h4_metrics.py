"""H4 Metric layer and consumers (ADR 0004)."""

from __future__ import annotations

from ..manifest import meta
from ..report import Finding
from ..sqlast import jinja_calls
from . import Context

REGISTRY = "models/metrics/_metrics__models.yml"
REQUIRED = ("metric", "period", "filters", "owner", "grain")
OUTPUTS = ("period_start", "account_id", "value")


def ancestors(ctx: Context, uid: str, seen: set | None = None) -> set:
    seen = set() if seen is None else seen
    node = ctx.manifest.nodes.get(uid) or {}
    for dep in node.get("depends_on", {}).get("nodes", []):
        if dep.startswith("model.") and dep not in seen:
            seen.add(dep)
            ancestors(ctx, dep, seen)
    return seen


def check(ctx: Context) -> list[Finding]:
    out: list[Finding] = []
    m = ctx.manifest
    models = m.models()
    metrics: dict[str, dict] = {}
    for node in models:
        name, path = node["name"], node["original_file_path"]
        if not name.startswith("mtr_"):
            continue
        metric, md, yml = name.removeprefix("mtr_"), meta(node), ctx.yml(node)
        if yml != REGISTRY:
            out.append(Finding("H4-registry", path, 0, "", f"no registry entry in {REGISTRY}", subject=name))
        else:
            missing = [k for k in REQUIRED if k not in md]
            if missing:
                out.append(Finding("H4-registry", yml, 0, name, f"registry entry lacks {', '.join(missing)}", subject=name))
            if md.get("metric", metric) != metric:
                out.append(Finding("H4-registry", yml, 0, name, f"registry entry names metric {md.get('metric')!r}",
                                   subject=name))
            if "period" in md and md["period"] not in ("month", "week"):
                out.append(Finding("H4-registry", yml, 0, name, f"period {md['period']!r} is not month or week", subject=name))
        if not any(c[0] == "dh_metric_filters" and c[1] and c[1][0] == metric for c in jinja_calls(ctx.raw(node))):
            out.append(Finding("H4-registry", path, 0, "", f"does not call dh_metric_filters('{metric}')", subject=name))
        analysis = ctx.analyses.get(node["unique_id"])
        produced = set(node.get("columns", {})) | (set(analysis.query.columns) if analysis else set())
        for col in OUTPUTS:
            if col not in produced:
                out.append(Finding("H4-registry", path, 0, "", f"does not output {col}", subject=name))
        metrics[metric] = node
    inputs = {metric: ancestors(ctx, node["unique_id"]) for metric, node in metrics.items()}
    for node in models:
        uid, name, path = node["unique_id"], node["name"], node["original_file_path"]
        analysis = ctx.analyses.get(uid)
        if name.startswith("mtr_") or analysis is None:
            continue
        for column, col in analysis.query.columns.items():
            for metric, mnode in metrics.items():
                if column not in (metric, f"{metric}_usd") or uid in inputs[metric]:
                    continue
                bases = {o[0] for o in col.origins}
                if bases != {f"__ref__{mnode['name']}"}:
                    out.append(Finding("H4-metric", path, analysis.lines.line(col.location), column,
                                       f"registered metric {metric} not read from {mnode['name']}", subject=name))
    exposed: set[str] = set()
    for e in m.exposures():
        deps = e.get("depends_on", {}).get("nodes", [])
        exposed.update(deps)
        targets = [m.nodes[d] for d in deps if d in m.nodes]
        path = e["original_file_path"]
        if len(targets) != len(deps) or not deps:
            out.append(Finding("H4-exposure", path, 0, e["name"], "depends on something that is not a model of the project",
                               subject=e["name"]))
        names = " or ".join(t["name"] for t in targets) or "its models"
        for column in meta(e).get("columns", []) or []:
            if not any((t.get("columns", {}).get(column, {}).get("description") or "").strip() for t in targets):
                out.append(Finding("H4-exposure", path, 0, e["name"], f"column {column} is not a column of {names}",
                                   subject=e["name"]))
    for node in models:
        if node["name"].startswith("mart_") and node["unique_id"] not in exposed and not meta(node).get("internal"):
            out.append(Finding("H4-exposure", ctx.yml(node), 0, node["name"], "not exposed and not marked meta.internal",
                               subject=node["name"]))
    return out
