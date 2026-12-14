"""H2 Vendor drops (ADR 0002)."""

from __future__ import annotations

import re

import yaml

from ..manifest import meta
from ..report import Finding
from ..sqlast import jinja_calls
from . import Context
from .h1_layers import layer

ROOT = re.compile(r"""^\s*read_\w+\(\s*['"]\{\{\s*env_var\(\s*['"](?P<var>DH_[A-Z_]+)['"]\s*\)\s*\}\}/""")
READER = re.compile(r"^\s*(read_\w+)\s*\(")


def location(ctx: Context, src: dict) -> tuple[str | None, str]:
    """A source table's external_location as written in its YAML, and whether the table or the whole
    source sets it."""
    path = ctx.manifest.project / src["original_file_path"]
    try:
        doc = yaml.safe_load(path.read_text()) or {}
    except (OSError, yaml.YAMLError):
        return None, "table"
    for source in doc.get("sources", []) or []:
        if source.get("name") != src["source_name"]:
            continue
        for table in source.get("tables", []) or []:
            if table.get("name") == src["name"]:
                loc = ((table.get("config") or {}).get("meta") or {}).get("external_location") or \
                      (table.get("meta") or {}).get("external_location")
                if loc:
                    return str(loc), "table"
        loc = ((source.get("config") or {}).get("meta") or {}).get("external_location") or \
              (source.get("meta") or {}).get("external_location")
        return (str(loc), "source") if loc else (None, "table")
    return None, "table"


def check(ctx: Context) -> list[Finding]:
    out: list[Finding] = []
    m, cfg = ctx.manifest, ctx.cfg
    clocks, sentinels = ctx.vars.get("dh_clocks") or {}, ctx.vars.get("dh_sentinels") or {}
    seen_source_level: set[str] = set()
    for src in m.sources():
        yml, label = src["original_file_path"], f"{src['source_name']}.{src['name']}"
        loc, level = location(ctx, src)
        subject = src["source_name"] if level == "source" else label
        if level == "source" and src["source_name"] in seen_source_level:
            pass
        else:
            if level == "source":
                seen_source_level.add(src["source_name"])
            want = "DH_CLOSE_ROOT" if src["source_name"] == "finance_close" else "DH_DROPS_ROOT"
            match = ROOT.match(loc or "")
            if not loc:
                out.append(Finding("H2-root", yml, 0, subject, "no meta.external_location", subject=subject))
            elif not match or match.group("var") != want:
                out.append(Finding("H2-root", yml, 0, subject, f"the location does not start at env_var('{want}')",
                                   subject=subject))
            reader = (READER.match(loc or "") or [None, ""])[1].lower()
            if reader in ("read_csv", "read_csv_auto") and not re.search(r"all_varchar\s*=\s*true", loc or "", re.I):
                out.append(Finding("H2-text", yml, 0, subject, "CSV is not read as text", subject=subject))
            if reader in ("read_json", "read_json_auto", "read_ndjson", "read_ndjson_auto"):
                out.append(Finding("H2-text", yml, 0, subject, "JSON lines are not read as objects", subject=subject))
        for cname, col in sorted(src.get("columns", {}).items()):
            cm = meta(col)
            obj = f"{label}.{cname}"
            if cm.get("kind") not in cfg.kinds:
                out.append(Finding("H2-columns", yml, 0, obj, f"kind {cm.get('kind')!r} is not one of {', '.join(cfg.kinds)}",
                                   subject=label))
            if cm.get("kind") == "vendor_ts" and cm.get("clock") not in clocks:
                out.append(Finding("H2-time", yml, 0, obj, f"clock {cm.get('clock')!r} is not in dh_clocks", subject=label))
            if cm.get("sentinels") and cm.get("sentinels") not in (sentinels.get(src["source_name"]) or {}):
                out.append(Finding("H2-sentinel", yml, 0, obj,
                                   f"no sentinels of kind {cm.get('sentinels')!r} for {src['source_name']} in dh_sentinels",
                                   subject=label))
    for node in m.models():
        path, name = node["original_file_path"], node["name"]
        uid = node["unique_id"]
        analysis = ctx.analyses.get(uid)
        for a in (analysis, ctx.incremental.get(uid)):
            if a is None:
                continue
            for fn, loc in a.wall:
                f = Finding("H2-wallclock", path, a.lines.line(loc), "", f"reads the wall clock ({fn})", subject=name)
                if f not in out:
                    out.append(f)
        here = layer(path)
        if not here or here[0] != "staging" or analysis is None:
            continue
        if "dh_drop_meta" not in {c[0] for c in jinja_calls(ctx.raw(node))}:
            out.append(Finding("H2-meta", path, 0, name, "does not select dh_drop_meta()", subject=name))
        srcs = [d for d in node.get("depends_on", {}).get("nodes", []) if d.startswith("source.")]
        if len(srcs) != 1:
            continue
        src = m.data["sources"][srcs[0]]
        relation = f"__source__{src['source_name']}__{src['name']}"
        declared = src.get("columns", {})
        label, vendor = f"{src['source_name']}.{src['name']}", src["source_name"]
        found: list[Finding] = []

        def add(rule: str, ref, column: str, message: str) -> None:
            f = Finding(rule, path, analysis.lines.line(ref.location), column, message, subject=name)
            if not any(g.rule == f.rule and g.obj == f.obj and g.message == f.message for g in found):
                found.append(f)

        for ref in analysis.refs:
            if not ref.raw or ref.raw[0] != relation:
                continue
            column = ref.raw[1]
            if column in cfg.reader_columns:
                continue
            cm = meta(declared[column]) if column in declared else {}
            if not cm.get("kind"):
                add("H2-columns", ref, column, f"not declared in {label}" if column not in declared else
                    f"has no meta.kind in {label}")
                continue
            kind, clock, sent = cm.get("kind"), cm.get("clock"), cm.get("sentinels")
            if ref.context == "identity":
                continue
            if kind == "vendor_ts":
                if ref.context != "convert":
                    add("H2-time", ref, column, "converted outside to_utc_ts" if ref.context == "use" else
                        "used without to_utc_ts")
                elif ref.args[0] != clock:
                    add("H2-time", ref, column, f"to_utc_ts clock {ref.args[0]!r} differs from the declared clock {clock!r}")
            if sent:
                if ref.context == "clean" or (ref.context == "convert" and ref.args[1] is not None):
                    v, k = ref.args if ref.context == "clean" else ref.args[1:]
                    if v != vendor or k != sent:
                        add("H2-sentinel", ref, column, f"clean_sentinel({v!r}, {k!r}) differs from the declared "
                            f"({vendor!r}, {sent!r})")
                else:
                    add("H2-sentinel", ref, column, "column with sentinels used outside clean_sentinel")
        out += found
    return out
