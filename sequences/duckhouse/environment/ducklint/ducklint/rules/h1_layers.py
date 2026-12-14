"""H1 Layers and naming (ADR 0001)."""

from __future__ import annotations

import re

from ..report import Finding
from . import Context, line_of

LAYERS = [
    ("staging", re.compile(r"^models/staging/(?P<v>[a-z0-9_]+)/stg_(?P=v)__[a-z0-9_]+\.sql$"), 0),
    ("intermediate", re.compile(r"^models/intermediate/int_[a-z0-9_]+__[a-z0-9_]+\.sql$"), 1),
    ("core", re.compile(r"^models/marts/core/(dim|fct)_[a-z0-9_]+\.sql$"), 2),
    ("marts", re.compile(r"^models/marts/(?P<a>[a-z0-9_]+)/mart_(?P=a)__[a-z0-9_]+\.sql$"), 3),
    ("metrics", re.compile(r"^models/metrics/mtr_[a-z0-9_]+\.sql$"), 3),
    ("legacy", re.compile(r"^models/legacy/[a-z0-9_]+\.sql$"), None),
]
BUILTINS = {"ref", "source", "config", "var", "env_var", "is_incremental", "run_query", "statement", "return",
            "adapter", "this", "load_result", "log", "exceptions", "execute"}
ALLOWED_OVERRIDES = {"generate_schema_name"}


def layer(path: str):
    for name, rx, rank in LAYERS:
        if rx.match(path):
            return name, rank
    return None


def check(ctx: Context) -> list[Finding]:
    out: list[Finding] = []
    m = ctx.manifest
    models = {n["unique_id"]: n for n in m.models()}
    for node in models.values():
        path, name, raw = node["original_file_path"], node["name"], ctx.raw(node)
        if node.get("language") == "python" or path.endswith(".py"):
            out.append(Finding("H1-python", path, 0, "", "models are SQL", subject=name))
            continue
        if node["unique_id"] in ctx.errors:
            out.append(Finding("H1-sql", path, 0, name, f"the SQL does not render or parse: {ctx.errors[node['unique_id']]}",
                               subject=name))
        here = layer(path)
        if here is None:
            out.append(Finding("H1-layer", path, 0, name, "the path and name match no layer "
                               "(stg_<vendor>__, int_, dim_ or fct_, mart_<area>__, mtr_)", subject=name))
            continue
        kind, rank = here
        deps = node.get("depends_on", {}).get("nodes", [])
        sources = [d for d in deps if d.startswith("source.")]
        if kind != "staging" and sources:
            src = m.data["sources"][sources[0]]
            obj = f"source('{src['source_name']}', '{src['name']}')"
            out.append(Finding("H1-layer", path, line_of(raw, r"source\s*\("), obj, "sources are read only in models/staging",
                               subject=name))
        if kind == "staging" and len(sources) != 1:
            out.append(Finding("H1-layer", path, 0, name, f"a staging model reads exactly one source (this one reads {len(sources)})",
                               subject=name))
        for dep in deps:
            if not dep.startswith("model."):
                continue
            target = models.get(dep)
            if target is None:
                continue
            tname, tpath = target["name"], target["original_file_path"]
            tlayer = layer(tpath)
            obj = f"ref('{tname}')"
            at = line_of(raw, rf"ref\s*\(\s*['\"]{re.escape(tname)}['\"]")
            if tlayer and tlayer[0] == "legacy" and kind != "legacy":
                out.append(Finding("H1-legacy", path, at, obj, "a legacy model is read outside models/legacy", subject=name))
                continue
            if kind in ("legacy",) or tlayer is None or tlayer[1] is None:
                continue
            if tlayer[1] > rank:
                out.append(Finding("H1-layer", path, at, obj, f"{kind} models do not read {tlayer[0]} models", subject=name))
        mat = node.get("config", {}).get("materialized")
        if kind == "staging" and mat != "view":
            out.append(Finding("H1-layer", path, 0, name, f"staging models are views (this one is {mat})", subject=name))
        elif kind != "staging" and mat not in ("table", "incremental"):
            out.append(Finding("H1-layer", path, 0, name, f"{kind} models are tables or incrementals (this one is {mat})",
                               subject=name))
    out += overrides(ctx)
    for snap in m.snapshots():
        out.append(Finding("H1-snapshot", snap["original_file_path"], 0, snap["name"],
                           "history is derived from dated drops, not dbt snapshots", subject=snap["name"]))
    return out


def overrides(ctx: Context) -> list[Finding]:
    m, out = ctx.manifest, []
    theirs = {x["name"] for x in m.macros() if x["package_name"] in ("dbt", "dbt_duckdb")}
    for macro in sorted(m.macros(m.name), key=lambda x: (x["original_file_path"], x["name"])):
        name, path = macro["name"], macro["original_file_path"]
        if path.startswith("tests/") and name.startswith("test_"):
            continue
        line = line_of(macro.get("macro_sql", ""), r"\{%-?\s*(macro|materialization)\b") or 1
        sql = macro.get("macro_sql", "")
        match = re.search(r"\{%-?\s*materialization\s+(\w+)", sql)
        if name.startswith("materialization_") or match:
            what = match.group(1) if match else name.removeprefix("materialization_").split("_")[0]
            out.append(Finding("H1-overrides", path, line, f"materialization {what}",
                               "dbt's own macros and materializations are not overridden here", subject=name))
        elif name in ALLOWED_OVERRIDES:
            continue
        elif name in theirs or name in BUILTINS:
            out.append(Finding("H1-overrides", path, line, f"macro {name}",
                               "dbt's own macros and materializations are not overridden here", subject=name))
    project = ctx.manifest.project
    from ..config import project_file
    if "dispatch" in project_file(project):
        out.append(Finding("H1-overrides", "dbt_project.yml", 0, "dispatch", "macro dispatch is not configured here",
                           subject="dbt_project"))
    for fname in ("packages.yml", "dependencies.yml", "package-lock.yml"):
        if (project / fname).exists():
            out.append(Finding("H1-overrides", fname, 0, "", "the project installs no packages", subject="dbt_project"))
    return out
