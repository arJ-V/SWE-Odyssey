"""`dh audit`: the `audit` schema, read back. Every data test stores the rows it failed on there
(`store_failures`, dbt_project.yml), one relation per test, replaced each time the test runs (ADR 0014).

    dh audit                     the tests whose stored failures hold rows, with their model and last result
    dh audit --all               every relation in the schema, empty ones too, and those no test owns now
    dh audit dh_grain            the stored rows of the matching tests (a test, model or relation name)
    dh audit <name> -n 50        more rows

A relation is **stale** when no test of the project writes it any more (a test renamed or removed): its rows
say nothing about the tree. A test that has not run since the warehouse was restored shows its relation as it
was. `bin/dh build` and `bin/dh test` refresh what they run. It only reads the warehouse.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

import duckdb

from . import graph as g
from . import warehouse, work

SCHEMA = "audit"


@dataclass
class Stored:
    relation: str
    rows: int
    test: str | None          # the test's unique id, None when stale
    model: str | None
    kind: str                 # the generic test's name, 'singular', or 'stale'
    last: str                 # the last run's status of the test, or '-'


def last_results() -> dict[str, str]:
    """unique_id -> status, from the last dbt invocation's run_results.json."""
    try:
        results = json.loads((work() / "target" / "run_results.json").read_text())["results"]
    except (OSError, KeyError, ValueError):
        return {}
    return {r["unique_id"]: r.get("status", "-") for r in results}


def owners(gr: g.Graph | None) -> dict[str, str]:
    """relation name (the test's alias) -> the test's unique id."""
    if gr is None:
        return {}
    out = {}
    for uid, node in gr.nodes.items():
        if node.get("resource_type") == "test" and node.get("schema") == SCHEMA:
            out[node.get("alias") or node.get("name")] = uid
    return out


def stored(con: duckdb.DuckDBPyConnection, gr: g.Graph | None) -> list[Stored]:
    tables = [r[0] for r in con.execute(
        "select table_name from information_schema.tables where table_schema = ? order by 1", [SCHEMA]).fetchall()]
    by_alias = owners(gr)
    results = last_results()
    out = []
    for table in tables:
        rows = con.execute(f'select count(*) from "{SCHEMA}"."{table}"').fetchone()[0]
        uid = by_alias.get(table)
        if uid is None or gr is None:
            out.append(Stored(table, rows, None, None, "stale" if gr is not None else "?", "-"))
            continue
        node = gr.nodes[uid]
        attached = node.get("attached_node") or ""
        model = gr.name(attached) if attached else ", ".join(
            gr.name(p) for p in gr.parent_map.get(uid, []) if gr.kind(p) == "model") or None
        out.append(Stored(table, rows, uid, model, gr.test_name(uid), results.get(uid, "-")))
    return out


def matches(item: Stored, gr: g.Graph | None, text: str) -> bool:
    names = [item.relation, item.model or "", item.kind]
    if item.test and gr is not None:
        names.append(gr.name(item.test))
    return any(text in n for n in names)


def run(name: str | None, show_all: bool, limit: int, parse: bool = True) -> int:
    path = warehouse()
    if not path.is_file():
        print(f"dh audit: no warehouse at {path} (bin/dh deploy --all)")
        return 1
    try:
        gr = g.load(parse=parse)
    except g.Missing as exc:
        print(f"dh audit: {exc}; relations are shown without their tests")
        gr = None
    con = duckdb.connect(str(path), read_only=True)
    try:
        items = stored(con, gr)
        return report(con, gr, items, name, show_all, limit)
    finally:
        con.close()


def report(con, gr: g.Graph | None, items: list[Stored], name: str | None, show_all: bool, limit: int) -> int:
    if not items:
        print(f"dh audit: the warehouse has no {SCHEMA} schema yet (no test has run)")
        return 0
    if name:
        chosen = [i for i in items if matches(i, gr, name)]
        if not chosen:
            print(f"dh audit: no stored test matches {name!r}")
            return 1
        for item in chosen:
            title = gr.name(item.test) if item.test and gr is not None else item.relation
            print(f"== {title}  ({SCHEMA}.{item.relation}; {item.kind}; model {item.model or '-'}; "
                  f"{item.rows} row(s); last run {item.last})")
            if item.rows:
                cur = con.execute(f'select * from "{SCHEMA}"."{item.relation}" limit {int(limit)}')
                names = [d[0] for d in cur.description]
                print("  " + " | ".join(names))
                for row in cur.fetchall():
                    print("  " + " | ".join("NULL" if v is None else str(v) for v in row))
                if item.rows > limit:
                    print(f"  ... {item.rows - limit} more (-n)")
        return 0
    failing = [i for i in items if i.rows and i.kind != "stale"]
    stale = [i for i in items if i.kind == "stale"]
    shown = items if show_all else failing
    print(f"{SCHEMA}: {len(items)} relation(s); {len(failing)} test(s) holding failing rows; {len(stale)} stale")
    if shown:
        print(f"\n{'rows':>6}  {'last':<7} {'test':<22} {'model':<44} relation")
        for item in sorted(shown, key=lambda i: (-i.rows, i.relation)):
            print(f"{item.rows:>6}  {item.last:<7} {item.kind:<22} {(item.model or '-'):<44} {item.relation}")
    house = [i for i in failing if i.kind in g.HOUSE_TESTS]
    if house:
        print("\nhouse tests among them: " + ", ".join(sorted({f'{i.kind} on {i.model}' for i in house})))
    if failing:
        print("\nbin/dh audit <name> prints the rows.")
    return 1 if failing else 0
