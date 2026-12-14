"""`dh explain`: one page about a model, source, exposure or export: where it lives, its grain and contract,
its columns, what it reads and what reads it, its tests, the files it feeds, the ducklint exemptions that
name it and the house rules (ADRs) that apply to it (ADR 0014).

    dh explain mart_finance__revenue_monthly
    dh explain tallybird.invoices          a source: where its files land and the columns staging reads
    dh explain kpi_board                   an exposure
    dh explain exports/board_pack.yml      an export spec (a bare name works when no node has it)
    dh explain <model> --sql               also the compiled SQL's path (after a build or `dbt compile`)

It reads the manifest (dh parses when the project changed), ducklint.toml and exports/*.yml. It reads no
warehouse.
"""

from __future__ import annotations

import re
import textwrap
import tomllib
from pathlib import Path

import yaml

from . import graph as g
from . import work

# Rules that belong to an area or a family of intermediates, by ADR number (only those that exist in
# docs/adr are cited).
AREA_ADRS = {"movements": "0010", "receivables": "0011", "product": "0012", "exports": "0013"}
PREFIX_ADRS = {"int_movements__": "0010", "int_ar__": "0011", "int_deferred__": "0011", "int_product__": "0012"}
CLOSE = re.compile(r"^int_[a-z0-9_]+__close$")


def adr_titles(repo: Path) -> dict[str, str]:
    out = {}
    for path in sorted((repo / "docs" / "adr").glob("[0-9][0-9][0-9][0-9]-*.md")):
        first = path.read_text().splitlines()[:1]
        title = first[0].lstrip("# ").strip() if first else path.stem
        out[path.name[:4]] = f"{title} (docs/adr/{path.name})"
    return out


def exemptions(repo: Path, name: str) -> list[dict]:
    path = repo / "ducklint.toml"
    if not path.is_file():
        return []
    try:
        data = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError:
        return []
    out = []
    for entry in data.get("exemptions", []) or []:
        obj = str(entry.get("object", ""))
        if obj == name or obj.startswith(name + "."):
            out.append(entry)
    return out


def adrs_for(gr: g.Graph, uid: str) -> list[str]:
    """The ADR numbers whose rules apply to a node, in order."""
    kind, name, layer = gr.kind(uid), gr.name(uid), gr.layer(uid)
    numbers: set[str] = set()
    if kind == "source":
        numbers |= {"0002"}
    if kind == "exposure":
        numbers |= {"0004"}
    if kind == "model":
        numbers |= {"0001", "0003"}
        if layer == "staging":
            numbers.add("0002")
        if layer == "metrics" or gr.meta(uid).get("metric"):
            numbers.add("0004")
        if layer == "marts":
            numbers.add("0004")
            area = g.area_of(gr.path(uid))
            if area in AREA_ADRS:
                numbers.add(AREA_ADRS[area])
        for prefix, number in PREFIX_ADRS.items():
            if name.startswith(prefix):
                numbers.add(number)
        if CLOSE.match(name) or any(CLOSE.match(gr.name(p)) for p in gr.parents(uid)):
            numbers.add("0005")
        if {"valid_from", "valid_to"} <= set(gr.columns(uid)):
            numbers.add("0006")
        if gr.config(uid).get("materialized") == "incremental":
            numbers |= {"0007", "0008"}
        if gr.exports_of(uid):
            numbers.add("0013")
        if gr.tests_of(uid) or gr.unit_tests_of(uid):
            numbers.add("0014")
    return sorted(numbers)


def _wrap(label: str, text: str) -> str:
    text = " ".join(str(text or "").split())
    if not text:
        return ""
    return textwrap.fill(text, width=110, initial_indent=f"  {label:<12}", subsequent_indent=" " * 14)


def _names(gr: g.Graph, uids: list[str], limit: int = 12) -> str:
    names = sorted(gr.name(u) for u in uids)
    return ", ".join(names[:limit]) + (f", ... ({len(names) - limit} more)" if len(names) > limit else "")


def _test_line(gr: g.Graph, test: str) -> str:
    node = gr.nodes.get(test) or {}
    meta = node.get("test_metadata") or {}
    kind = meta.get("name")
    if not kind:
        return f"singular  {gr.path(test)}"
    kwargs = meta.get("kwargs") or {}
    column = node.get("column_name") or kwargs.get("column_name")
    args = []
    for key in ("columns", "key", "period_key", "combination_of_columns", "to", "field", "values"):
        if key in kwargs and kwargs[key] not in (None, ""):
            value = kwargs[key]
            args.append(f"{key}={value if not isinstance(value, list) else '[' + ', '.join(map(str, value)) + ']'}")
    severity = (node.get("config") or {}).get("severity", "")
    label = g.HOUSE_TESTS.get(kind, "")
    return (f"{kind}" + (f"({column})" if column else "") + (f" {' '.join(args)}" if args else "")
            + (f"  severity {severity.lower()}" if severity and severity.lower() != "error" else "")
            + (f"  [house: {label}]" if label else ""))


def model_page(gr: g.Graph, uid: str, sql: bool) -> list[str]:
    cfg, meta = gr.config(uid), gr.meta(uid)
    node = gr.nodes[uid]
    out = [f"model {gr.name(uid)}"]
    out.append(f"  {'file':<12}{gr.path(uid)}" + (f"  (YAML: {gr.yml(uid)})" if gr.yml(uid) else "  (no YAML entry)"))
    relation = node.get("relation_name") or f"{node.get('schema')}.{node.get('alias') or node.get('name')}"
    out.append(f"  {'layer':<12}{gr.where(uid)}; {cfg.get('materialized', '?')}; relation {relation}")
    grain = meta.get("grain")
    tests = gr.tests_of(uid)
    has_grain_test = any(gr.test_name(t) == "dh_grain" for t in tests)
    out.append(f"  {'grain':<12}" + (f"[{', '.join(map(str, grain))}]" if grain else "not declared")
               + ("; dh_grain tested" if has_grain_test else "; no dh_grain test"))
    contract = (cfg.get("contract") or {}).get("enforced")
    out.append(f"  {'contract':<12}{'enforced' if contract else 'not enforced'}")
    if cfg.get("materialized") == "incremental":
        out.append(f"  {'incremental':<12}unique_key {cfg.get('unique_key')}; strategy {cfg.get('incremental_strategy')}; "
                   f"on_schema_change {cfg.get('on_schema_change')}"
                   + (f"; landing {meta['landing']}" if meta.get("landing") else "")
                   + (f"; event time {meta['event_time']}" if meta.get("event_time") else ""))
    if meta.get("metric") or gr.layer(uid) == "metrics":
        out.append(f"  {'metric':<12}{meta.get('metric', '?')}; period {meta.get('period', '?')}; "
                   f"filters {', '.join(meta.get('filters') or []) or 'none'}; owner {meta.get('owner', '?')}")
    exposures = gr.exposures_of(uid)
    if exposures:
        out.append(f"  {'exposed':<12}{_names(gr, exposures)}")
    elif meta.get("internal"):
        out.append(f"  {'exposed':<12}no: internal (meta.internal)")
    exports = gr.exports_of(uid)
    if exports:
        out.append(f"  {'exported':<12}" + ", ".join(f"{e.label} ({e.spec})" for e in exports))
    line = _wrap("about", node.get("description"))
    if line:
        out.append(line)
    columns = gr.columns(uid)
    if columns:
        out.append(f"\ncolumns ({len(columns)} documented):")
        width = max(len(c) for c in columns)
        for name, col in columns.items():
            kind = col.get("data_type") or ""
            desc = " ".join((col.get("description") or "").split())
            if len(desc) > 80:
                desc = desc[:77] + "..."
            out.append(f"  {name:<{width}}  {kind:<14} {desc}")
    parents = gr.parents(uid)
    children = gr.children(uid)
    below = [u for _, u, _ in gr.walk(uid, down=True) if gr.kind(u) == "model"]
    out.append("\nreads:      " + (_names(gr, parents, 20) or "nothing"))
    out.append("read by:    " + (_names(gr, [c for c in children if gr.kind(c) == "model"], 20) or "no model")
               + (f"  ({len(below)} model(s) at every level: bin/dh lineage {gr.name(uid)})" if below else ""))
    close_parents = [p for p in parents if CLOSE.match(gr.name(p))]
    if close_parents or CLOSE.match(gr.name(uid)):
        reconciled = [t for t in tests if gr.test_name(t) == "dh_close_reconciles"]
        out.append("close:      " + ("reads " + _names(gr, close_parents) if close_parents else "a close model")
                   + ("; reconciled here (dh_close_reconciles)" if reconciled
                      else "; reconciled on its readers or not at all: H5-close checks (ADR 0005)"))
    out.append(f"\ntests ({len(tests)} data, {len(gr.unit_tests_of(uid))} unit; bin/dh test --model {gr.name(uid)}):")
    for test in tests:
        out.append(f"  {_test_line(gr, test)}")
    for unit in gr.unit_tests_of(uid):
        test = gr.unit_tests[unit]
        desc = " ".join((test.get("description") or "").split())
        out.append(f"  unit {test.get('name')}  ({test.get('original_file_path')})"
                   + (f"\n       {desc[:150]}{'...' if len(desc) > 150 else ''}" if desc else ""))
    found = exemptions(gr.repo, gr.name(uid))
    if found:
        out.append("\nducklint exemptions (ducklint.toml):")
        for entry in found:
            out.append(f"  {entry.get('rule')} {entry.get('object')}: {entry.get('ticket')}, owner {entry.get('owner')}, "
                       f"until {entry.get('expires')}")
    if sql:
        compiled = work() / "target" / "compiled" / node.get("package_name", "") / gr.path(uid)
        out.append(f"\ncompiled SQL: {compiled}" + ("" if compiled.is_file() else " (not compiled yet: bin/dh build or dbt compile)"))
    return out


def source_page(gr: g.Graph, uid: str) -> list[str]:
    node = gr.nodes[uid]
    meta = gr.meta(uid)
    out = [f"source {gr.name(uid)}", f"  {'file':<12}{gr.path(uid)}"]
    location = meta.get("external_location") or node.get("external") or ""
    if location:
        out.append(f"  {'reads':<12}{location}")
    line = _wrap("about", node.get("description"))
    if line:
        out.append(line)
    columns = gr.columns(uid)
    if columns:
        out.append(f"\ncolumns ({len(columns)} declared):")
        width = max(len(c) for c in columns)
        for name, col in columns.items():
            cmeta = {**(col.get("meta") or {}), **((col.get("config") or {}).get("meta") or {})}
            extras = [f"kind {cmeta['kind']}"] if cmeta.get("kind") else []
            if cmeta.get("clock"):
                extras.append(f"clock {cmeta['clock']}")
            if cmeta.get("sentinels"):
                extras.append(f"sentinels {cmeta['sentinels']}")
            out.append(f"  {name:<{width}}  {'; '.join(extras)}")
    readers = [c for c in gr.children(uid) if gr.kind(c) == "model"]
    out.append("\nread by:    " + (_names(gr, readers) or "no model"))
    out.append("freshness:  bin/dh freshness --source " + gr.name(uid))
    return out


def exposure_page(gr: g.Graph, uid: str) -> list[str]:
    node = gr.nodes[uid]
    owner = node.get("owner") or {}
    out = [f"exposure {gr.name(uid)}", f"  {'file':<12}{gr.path(uid)}",
           f"  {'type':<12}{node.get('type', '')}" + (f"; maturity {node['maturity']}" if node.get("maturity") else ""),
           f"  {'owner':<12}{owner.get('name') or ''} {owner.get('email') or ''}".rstrip()]
    line = _wrap("about", node.get("description"))
    if line:
        out.append(line)
    out.append("  reads       " + _names(gr, gr.parents(uid), 30))
    cols = gr.meta(uid).get("columns") or []
    if cols:
        out.append(f"  columns     {', '.join(map(str, cols))}")
    return out


def export_page(gr: g.Graph, name: str) -> list[str] | None:
    path = gr.repo / "exports" / f"{name}.yml"
    if not path.is_file():
        return None
    spec = yaml.safe_load(path.read_text()) or {}
    out = [f"export {spec.get('name', name)}", f"  {'file':<12}exports/{name}.yml",
           f"  {'owner':<12}{spec.get('owner', '')}", f"  {'format':<12}{spec.get('format', 'csv')}",
           f"  {'path':<12}$DH_LAKE_ROOT/{spec.get('path', '')}"]
    for use in [u for u in gr.exports() if u.spec == f"exports/{name}.yml"]:
        try:
            model = gr.find(use.model)
            where = gr.where(model)
        except g.Missing:
            where = "no such model"
        out.append(f"\n  {use.label}: {use.model} ({where})")
        if use.columns:
            out.append(f"    columns {', '.join(use.columns)}")
    out.append("\nThe columns and their types are the contract (ADR 0013); bin/dh deploy --component exports checks and writes it.")
    return out


def run(name: str, sql: bool, parse: bool = True) -> int:
    try:
        gr = g.load(parse=parse)
    except g.Missing as exc:
        print(f"dh explain: {exc}")
        return 1
    return show(gr, name, sql)


def show(gr: g.Graph, name: str, sql: bool = False) -> int:
    spec = re.fullmatch(r"(?:exports/)?([a-z][a-z0-9_]*)\.yml", name)
    if spec:
        page = export_page(gr, spec.group(1))
        print("\n".join(page) if page else f"dh explain: no export spec exports/{spec.group(1)}.yml")
        return 0 if page else 1
    try:
        uid = gr.find(name)
    except g.Missing as exc:
        page = export_page(gr, name)
        if page is None:
            print(f"dh explain: {exc}")
            return 1
        print("\n".join(page))
        return 0
    kind = gr.kind(uid)
    if kind == "model":
        lines = model_page(gr, uid, sql)
    elif kind == "source":
        lines = source_page(gr, uid)
    elif kind == "exposure":
        lines = exposure_page(gr, uid)
        if (gr.repo / "exports" / f"{gr.name(uid)}.yml").is_file():
            lines.append(f"  also an export of that name: bin/dh explain exports/{gr.name(uid)}.yml")
    else:
        lines = [f"{kind} {gr.name(uid)}", f"  {'file':<12}{gr.path(uid)}",
                 "read by:    " + (_names(gr, gr.children(uid)) or "nothing")]
    titles = adr_titles(gr.repo)
    numbers = [n for n in adrs_for(gr, uid) if n in titles]
    if numbers:
        lines.append("\nhouse rules:")
        lines += [f"  {titles[n]}" for n in numbers]
    print("\n".join(lines))
    return 0
