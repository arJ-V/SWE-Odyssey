"""Each model's SQL as DuckDB itself parses it (json_serialize_sql), and where its columns come from.

render() turns a model's Jinja into SQL without dbt and without a warehouse: ref() and source() become
placeholder relations, the project's own macros are expanded, and two house macros stay visible as
markers, so the rules can see how a vendor column is converted and cleaned:

    to_utc_ts(col, clock)                -> __dh_to_utc_ts(col, 'clock')
    clean_sentinel(col, vendor, kind)    -> __dh_clean_sentinel(col, 'vendor', 'kind')

analyze() walks DuckDB's parse tree: every column reference, resolved through CTEs, subqueries and joins
to the relation and column it reads (`raw`, when it is that column passed through unchanged) and to every
relation column it is computed from (`origins`), with the context it is used in.
"""

from __future__ import annotations

import datetime
import difflib
import itertools
import json
import os
import re
from dataclasses import dataclass, field
from types import SimpleNamespace

import duckdb
import jinja2
import jinja2.ext
import jinja2.nodes
import jinja2.sandbox

MARKER_TIME = "__dh_to_utc_ts"
MARKER_CLEAN = "__dh_clean_sentinel"


class RenderError(Exception):
    pass


# --- rendering -------------------------------------------------------------------------------------

class _Stub:
    """Whatever dbt offers that ducklint has no use for: callable, indexable, renders as nothing."""

    def __call__(self, *args, **kwargs):
        return _Stub()

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return _Stub()

    def __getitem__(self, key):
        return _Stub()

    def __iter__(self):
        return iter(())

    def __bool__(self):
        return False

    def __str__(self):
        return ""


class _Undefined(jinja2.ChainableUndefined):
    def __call__(self, *args, **kwargs):
        return self


class _Relation(str):
    def __new__(cls, name: str, kind: str):
        rel = super().__new__(cls, f'"__{kind}__{name}"')
        rel.identifier = rel.name = rel.table = name
        rel.schema, rel.database = kind, "ducklint"
        return rel

    def include(self, *args, **kwargs):
        return self

    def render(self):
        return str(self)


class _Config:
    def __call__(self, *args, **kwargs):
        return ""

    def get(self, key, default=None):
        return default

    def require(self, key):
        return ""


class _Dbt:
    """dbt's cross-database macros (dbt.dateadd(...)) as marker calls, so what they read stays visible."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *args, **kwargs: f"__dbt_{name}({', '.join(str(a) for a in args)})"


def _raise(message="", *args, **kwargs):
    raise RenderError(str(message))


def environment(vars_: dict, incremental: bool) -> jinja2.sandbox.SandboxedEnvironment:
    env = jinja2.sandbox.SandboxedEnvironment(extensions=[jinja2.ext.do, jinja2.ext.loopcontrols],
                                              undefined=_Undefined, autoescape=False)

    def var(name, default=None):
        return vars_.get(name, default if default is not None else "")

    env.globals.update(
        ref=lambda *args, **kwargs: _Relation(str(args[-1]), "ref"),
        source=lambda source, table: _Relation(f"{source}__{table}", "source"),
        this=_Relation("this", "this"),
        config=_Config(),
        var=var,
        env_var=lambda name, default="": os.environ.get(name, default),
        is_incremental=lambda: incremental,
        should_full_refresh=lambda: False,
        execute=False,
        flags=_Stub(),
        target=SimpleNamespace(name="ducklint", schema="main", type="duckdb", profile_name="ducklint", threads=1,
                               database="ducklint"),
        adapter=_Stub(),
        api=_Stub(),
        run_query=lambda *args, **kwargs: None,
        statement=lambda *args, caller=None, **kwargs: "",
        load_result=lambda *args, **kwargs: None,
        log=lambda *args, **kwargs: "",
        print=lambda *args, **kwargs: "",
        exceptions=SimpleNamespace(raise_compiler_error=_raise, warn=lambda *a, **k: "",
                                   raise_not_implemented=_raise),
        modules=SimpleNamespace(datetime=datetime, re=re, itertools=itertools),
        graph={"nodes": {}, "sources": {}, "exposures": {}},
        model=_Stub(),
        dbt=_Dbt(),
        run_started_at="__dbt_run_started_at()",
        invocation_id="ducklint",
        tojson=json.dumps,
        fromjson=json.loads,
        zip=zip,
        set=set,
        local_md5=lambda text: "",
        **{"return": lambda value="": value},
    )
    env.globals["to_utc_ts"] = lambda column, clock: f"{MARKER_TIME}({column}, '{clock}')"
    env.globals["clean_sentinel"] = lambda column, vendor, kind: f"{MARKER_CLEAN}({column}, '{vendor}', '{kind}')"
    return env


MARKED = ("to_utc_ts", "clean_sentinel")


def usable_macros(macros: list[dict]) -> list[str]:
    """The project's macro definitions ducklint can expand (not the two markers, generic tests or
    materializations, which are not used inside models)."""
    out = []
    for m in macros:
        sql = m.get("macro_sql", "")
        if m["name"] in MARKED or m["name"].startswith(("test_", "materialization_")):
            continue
        if "{% test" in sql or "{% materialization" in sql or "{%- materialization" in sql:
            continue
        out.append(sql)
    return out


def render(raw: str, macros: list[str], vars_: dict, incremental: bool) -> str:
    env = environment(vars_, incremental)
    try:
        module = env.from_string("\n".join(macros)).make_module()
        for name in dir(module):
            if not name.startswith("_"):
                env.globals.setdefault(name, getattr(module, name))
        return env.from_string(raw).render()
    except RenderError:
        raise
    except jinja2.TemplateError as exc:
        raise RenderError(f"{type(exc).__name__}: {exc}") from exc
    except Exception as exc:  # noqa: BLE001 - a model ducklint cannot render is a finding, not a crash
        raise RenderError(f"{type(exc).__name__}: {exc}") from exc


def jinja_calls(raw: str) -> list[tuple[str, list, int]]:
    """Every call in a model's Jinja: (name, constant arguments, line)."""
    env = jinja2.Environment(extensions=[jinja2.ext.do, jinja2.ext.loopcontrols])
    try:
        tree = env.parse(raw)
    except jinja2.TemplateSyntaxError:
        return []
    calls = []
    for call in tree.find_all(jinja2.nodes.Call):
        if isinstance(call.node, jinja2.nodes.Name):
            args = [a.value if isinstance(a, jinja2.nodes.Const) else None for a in call.args]
            calls.append((call.node.name, args, call.lineno))
    return calls


class LineMap:
    """Rendered lines to the model file's lines. Lines that survive rendering unchanged anchor the map;
    a line between two anchors maps to the most similar file line between them (a line a macro expanded
    maps to the line that called it)."""

    def __init__(self, raw: str, rendered: str) -> None:
        self.rendered = rendered
        raw_lines = [l.strip() for l in raw.splitlines()]
        out_lines = [l.strip() for l in rendered.splitlines()]
        anchors: dict[int, int] = {}
        matcher = difflib.SequenceMatcher(a=out_lines, b=raw_lines, autojunk=False)
        for block in matcher.get_matching_blocks():
            for k in range(block.size):
                if out_lines[block.a + k]:
                    anchors[block.a + k] = block.b + k
        self.full: list[int] = []
        last = 0
        keys = sorted(anchors)
        for i, text in enumerate(out_lines):
            if i in anchors:
                last = anchors[i]
                self.full.append(last + 1)
                continue
            nxt = next((anchors[k] for k in keys if k > i), len(raw_lines))
            window = range(last, max(last + 1, nxt))
            best, score = last, 0.0
            if text:
                for j in window:
                    if j < len(raw_lines):
                        ratio = difflib.SequenceMatcher(a=text, b=raw_lines[j], autojunk=False).ratio()
                        if ratio > score:
                            best, score = j, ratio
            self.full.append((best if score >= 0.3 else last) + 1)
        self.full.append(last + 1)

    def line(self, location: int | None) -> int:
        if location is None:
            return 0
        n = self.rendered.count("\n", 0, max(0, location))
        return self.full[min(n, len(self.full) - 1)]


def parse(sql: str, con=None) -> dict:
    con = con or duckdb.connect()
    tree = json.loads(con.execute("select json_serialize_sql(?)", [sql]).fetchone()[0])
    if tree.get("error"):
        raise RenderError(tree.get("error_message", "the SQL does not parse"))
    statements = tree.get("statements", [])
    if len(statements) != 1:
        raise RenderError(f"expected one SELECT statement, found {len(statements)}")
    return statements[0]["node"]


# --- lineage ---------------------------------------------------------------------------------------

Origin = tuple[str, str]   # (relation, column): relation is "__source__x__y", "__ref__m", "__this__", "func:f"


@dataclass
class Col:
    raw: Origin | None                      # this relation column, passed through unchanged
    origins: frozenset = frozenset()        # every relation column it is computed from
    location: int | None = None


@dataclass
class Ref:
    raw: Origin | None
    origins: frozenset
    context: str                            # identity | use | clean | convert
    args: tuple = ()                        # clean: (vendor, kind); convert: (clock, vendor, kind)
    location: int | None = None
    name: str = ""


@dataclass
class Query:
    columns: dict = field(default_factory=dict)       # output name -> Col (in order)
    stars: list = field(default_factory=list)         # FromItems a * selects from
    location: int | None = None


@dataclass
class FromItem:
    alias: str
    base: str | None = None                 # a relation (placeholder name) or table function
    query: Query | None = None
    renames: list = field(default_factory=list)


@dataclass
class Scope:
    ctes: dict
    items: list
    outer: "Scope | None" = None
    select: dict | None = None              # select-list aliases (for WHERE, QUALIFY, ORDER BY)


class Analyzer:
    def __init__(self, wall_clock: list[str]) -> None:
        self.refs: list[Ref] = []
        self.wall: list[tuple[str, int | None]] = []
        self.wall_clock = set(wall_clock)
        self.lambda_names: set[str] = set()

    # -- queries ---------------------------------------------------------------------------------
    def query(self, node: dict, ctes: dict, outer: Scope | None) -> Query:
        kind = node.get("type")
        ctes = dict(ctes)
        for entry in (node.get("cte_map") or {}).get("map", []):
            ctes[entry["key"]] = self.query(entry["value"]["query"]["node"], ctes, outer)
        if kind == "SET_OPERATION_NODE":
            left = self.query(node["left"], ctes, outer)
            right = self.query(node["right"], ctes, outer)
            out = Query(location=left.location)
            rcols = list(right.columns.values())
            for i, (name, col) in enumerate(left.columns.items()):
                other = rcols[i] if i < len(rcols) else Col(None)
                out.columns[name] = Col(None, col.origins | other.origins, col.location)
            out.stars = left.stars + right.stars
            return out
        if kind == "RECURSIVE_CTE_NODE":
            return self.query(node["left"], ctes, outer)
        if kind != "SELECT_NODE":
            return Query()
        items = self.from_items(node.get("from_table"), ctes, outer)
        scope = Scope(ctes, items, outer)
        out = Query()
        for i, item in enumerate(node.get("select_list", [])):
            if item.get("class") == "STAR" and not item.get("expr") and not item.get("columns"):
                rel = item.get("relation_name")
                chosen = [it for it in items if it.alias == rel] if rel else items
                for it in chosen:
                    excluded = {e if isinstance(e, str) else str(e) for e in item.get("exclude_list", [])}
                    out.stars.append(it if not excluded else FromItem(it.alias, it.base, it.query, it.renames))
                continue
            name = item.get("alias") or self.default_name(item, i)
            out.columns[name] = self.select_item(item, scope)
            out.location = out.location if out.location is not None else item.get("query_location")
        scope.select = out.columns
        for key in ("where_clause", "having", "qualify"):
            if node.get(key):
                self.walk(node[key], scope)
        for expr in node.get("group_expressions", []) or []:
            self.walk(expr, scope)
        for modifier in node.get("modifiers", []) or []:
            self.walk(modifier, scope)
        return out

    @staticmethod
    def default_name(item: dict, i: int) -> str:
        if item.get("class") == "COLUMN_REF":
            return item["column_names"][-1]
        return f"#{i}"

    def from_items(self, table: dict | None, ctes: dict, outer: Scope | None) -> list[FromItem]:
        if not table:
            return []
        kind = table.get("type")
        alias = table.get("alias") or ""
        if kind == "BASE_TABLE":
            name = table.get("table_name", "")
            if name in ctes and not table.get("schema_name"):
                return [FromItem(alias or name, query=ctes[name], renames=table.get("column_name_alias") or [])]
            return [FromItem(alias or name, base=name, renames=table.get("column_name_alias") or [])]
        if kind == "JOIN":
            left = self.from_items(table.get("left"), ctes, outer)
            right = self.from_items(table.get("right"), ctes, outer)
            if table.get("condition"):
                self.walk(table["condition"], Scope(ctes, left + right, outer))
            return left + right
        if kind == "SUBQUERY":
            q = self.query(table["subquery"]["node"], ctes, outer)
            return [FromItem(alias, query=q, renames=table.get("column_name_alias") or [])]
        if kind == "TABLE_FUNCTION":
            fn = table.get("function", {})
            self.walk(fn, Scope(ctes, [], outer))
            return [FromItem(alias or fn.get("function_name", ""), base=f"func:{fn.get('function_name', '')}",
                             renames=table.get("column_name_alias") or [])]
        if kind == "EXPRESSION_LIST":
            for row in table.get("values", []) or []:
                for expr in row:
                    self.walk(expr, Scope(ctes, [], outer))
            return [FromItem(alias, base="values", renames=table.get("expected_names") or [])]
        return []

    # -- resolution ------------------------------------------------------------------------------
    def in_item(self, item: FromItem, column: str) -> Col | None:
        if item.renames and column in item.renames and item.query is not None:
            cols = list(item.query.columns.values())
            idx = item.renames.index(column)
            return cols[idx] if idx < len(cols) else None
        if item.base is not None:
            origin = (item.base, column)
            return Col(origin, frozenset({origin}))
        q = item.query
        if column in q.columns:
            return q.columns[column]
        for star in q.stars:
            found = self.in_item(star, column)
            if found is not None:
                return found
        return None

    def knows(self, item: FromItem, column: str) -> bool | None:
        """True if the item has the column, False if it has not, None when unknowable (a relation)."""
        if item.base is not None:
            return True if column in item.renames else None
        q = item.query
        if column in q.columns or column in item.renames:
            return True
        unknown = False
        for star in q.stars:
            k = self.knows(star, column)
            if k:
                return True
            unknown = unknown or k is None
        return None if unknown else False

    def resolve(self, parts: list[str], scope: Scope | None) -> Col | None:
        while scope is not None:
            found = self.resolve_here(parts, scope)
            if found is not None:
                return found
            scope = scope.outer
        return None

    def resolve_here(self, parts: list[str], scope: Scope) -> Col | None:
        items = scope.items
        if len(parts) >= 2:
            for qual, column in ((parts[-2], parts[-1]), (parts[0], parts[1])):
                for it in items:
                    if it.alias == qual:
                        return self.in_item(it, column)
        name = parts[0]
        sure = [it for it in items if self.knows(it, name) is True]
        maybe = [it for it in items if self.knows(it, name) is None]
        chosen = sure[:1] or (maybe if len(maybe) == 1 else [])
        if not chosen and maybe:
            cols = [self.in_item(it, name) for it in maybe]
            cols = [c for c in cols if c]
            return Col(None, frozenset().union(*(c.origins for c in cols))) if cols else None
        if chosen:
            return self.in_item(chosen[0], name)
        if scope.select and name in scope.select:
            return scope.select[name]
        return None

    # -- expressions -----------------------------------------------------------------------------
    @staticmethod
    def const(node: dict | None):
        if node and node.get("class") == "CONSTANT":
            return node.get("value", {}).get("value")
        return None

    def extraction(self, node: dict, scope: Scope) -> tuple[Col | None, str] | None:
        """json->>'key' on a JSON column read from a relation: that relation's column `key`."""
        if node.get("class") == "FUNCTION" and node.get("function_name") == "->>":
            kids = node.get("children", [])
            if len(kids) == 2 and kids[0].get("class") == "COLUMN_REF" and isinstance(self.const(kids[1]), str):
                base = self.resolve(kids[0]["column_names"], scope)
                if base is not None and base.raw is not None:
                    origin = (base.raw[0], self.const(kids[1]))
                    return Col(origin, frozenset({origin}), node.get("query_location")), self.const(kids[1])
        return None

    def colref(self, node: dict, scope: Scope) -> tuple[Col | None, str] | None:
        if node.get("class") == "COLUMN_REF":
            parts = node["column_names"]
            return self.resolve(parts, scope), parts[-1]
        return self.extraction(node, scope)

    def record(self, node: dict, scope: Scope, context: str, args: tuple = ()) -> Col | None:
        if node.get("class") == "COLUMN_REF" and len(node["column_names"]) == 1 and \
                node["column_names"][0].lower() in self.wall_clock:
            # DuckDB reads an unqualified current_date (current_timestamp, ...) as the function.
            self.wall.append((node["column_names"][0].lower(), node.get("query_location")))
            return None
        found = self.colref(node, scope)
        if found is None:
            return None
        col, name = found
        if col is None:
            if node.get("class") == "COLUMN_REF" and len(node["column_names"]) == 1:
                if name.lower() in self.wall_clock:
                    self.wall.append((name.lower(), node.get("query_location")))
                    return None
                if name in self.lambda_names:
                    return None
            self.refs.append(Ref(None, frozenset(), context, args, node.get("query_location"), name))
            return None
        self.refs.append(Ref(col.raw, col.origins, context, args, node.get("query_location"), name))
        return col

    def select_item(self, item: dict, scope: Scope) -> Col:
        if item.get("class") == "COLUMN_REF" or self.extraction(item, scope):
            col = self.record(item, scope, "identity")
            if col is not None:
                return Col(col.raw, col.origins, item.get("query_location"))
            return Col(None, frozenset(), item.get("query_location"))
        before = len(self.refs)
        self.walk(item, scope)
        origins = frozenset().union(*(r.origins for r in self.refs[before:])) if len(self.refs) > before else frozenset()
        return Col(None, origins, item.get("query_location"))

    def walk(self, node, scope: Scope, context: str = "use") -> None:
        if isinstance(node, list):
            for x in node:
                self.walk(x, scope, context)
            return
        if not isinstance(node, dict):
            return
        cls = node.get("class")
        if cls == "COLUMN_REF":
            self.record(node, scope, context)
            return
        if cls == "SUBQUERY":
            self.query(node["subquery"]["node"], scope.ctes, scope)
            self.walk(node.get("child"), scope)
            return
        if cls == "LAMBDA":
            lhs = node.get("lhs") or {}
            for ref in ([lhs] if isinstance(lhs, dict) else lhs):
                if isinstance(ref, dict) and ref.get("class") == "COLUMN_REF":
                    self.lambda_names.add(ref["column_names"][-1])
                elif isinstance(ref, dict) and ref.get("class") == "FUNCTION":
                    for c in ref.get("children", []):
                        if c.get("class") == "COLUMN_REF":
                            self.lambda_names.add(c["column_names"][-1])
            self.walk(node.get("expr"), scope)
            return
        if cls == "FUNCTION":
            name = (node.get("function_name") or "").lower()
            kids = node.get("children", [])
            if name in self.wall_clock or name.removeprefix("__dbt_") in self.wall_clock:
                self.wall.append((name.removeprefix("__dbt_"), node.get("query_location")))
            if name == MARKER_CLEAN and kids:
                args = (self.const(kids[1]) if len(kids) > 1 else None, self.const(kids[2]) if len(kids) > 2 else None)
                if self.colref(kids[0], scope):
                    self.record(kids[0], scope, "clean", args)
                else:
                    self.walk(kids[0], scope)
                self.walk(kids[1:], scope)
                return
            if name == MARKER_TIME and kids:
                clock = self.const(kids[1]) if len(kids) > 1 else None
                first = kids[0]
                inner = first.get("children", []) if (first.get("function_name") or "").lower() == MARKER_CLEAN else None
                if self.colref(first, scope):
                    self.record(first, scope, "convert", (clock, None, None))
                elif inner and self.colref(inner[0], scope):
                    vendor = self.const(inner[1]) if len(inner) > 1 else None
                    kind = self.const(inner[2]) if len(inner) > 2 else None
                    self.record(inner[0], scope, "convert", (clock, vendor, kind))
                else:
                    self.walk(first, scope)
                self.walk(kids[1:], scope)
                return
            if name == "->>" and self.extraction(node, scope):
                self.record(node, scope, context)
                return
        for key, value in node.items():
            if isinstance(value, (dict, list)) and key not in ("value", "cast_type", "type_info"):
                self.walk(value, scope, context)


@dataclass
class Analysis:
    query: Query
    refs: list
    wall: list
    lines: LineMap


def analyze(raw: str, macros: list[str], vars_: dict, wall_clock: list[str], incremental: bool = False,
            con=None) -> Analysis:
    sql = render(raw, macros, vars_, incremental)
    tree = parse(sql, con)
    analyzer = Analyzer(wall_clock)
    q = analyzer.query(tree, {}, None)
    return Analysis(q, analyzer.refs, analyzer.wall, LineMap(raw, sql))
