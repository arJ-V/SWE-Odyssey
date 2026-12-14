"""P26 (found while probing the drops): `->>` binds more loosely than AND and OR. In
`where dt = '2026-09-14' and json->>'is_test' = 'Y'` DuckDB reads `((dt = ... and json) ->> 'is_test') = 'Y'` and
fails casting the JSON object to a boolean; alone, or parenthesized, the extraction compares as meant."""
import json
import tempfile

from _common import Checks, duck

c = Checks("P26")
path = tempfile.mkdtemp() + "/a.jsonl"
open(path, "w").write(json.dumps({"segment": "Internal", "is_test": "Y"}) + "\n")
con = duck()
src = f"read_ndjson_objects('{path}')"
alone = con.execute(f"select count(*) from {src} where json->>'segment' = 'Internal'").fetchone()[0]
c.check(alone == 1, f"alone in WHERE: {alone} row")
try:
    got = con.execute(f"select count(*) from {src} where true and json->>'segment' = 'Internal'").fetchone()[0]
    c.check(False, f"after AND: no error, {got} row(s)")
except Exception as exc:  # noqa: BLE001
    c.check("cast" in str(exc).lower(), f"after AND: {str(exc).splitlines()[0][:110]}")
got = con.execute(f"select count(*) from {src} where true and (json->>'segment') = 'Internal'").fetchone()[0]
c.check(got == 1, f"parenthesized after AND: {got} row")
tree = json.loads(con.execute("select json_serialize_sql(?)", ["select 1 from t where a and json->>'k' = 'v'"]).fetchone()[0])
top = tree["statements"][0]["node"]["where_clause"]
left = top.get("left") or {}
inner = (left.get("children") or [{}])[0]
c.check(top.get("class") == "COMPARISON" and left.get("function_name") == "->>" and inner.get("class") == "CONJUNCTION",
        f"parse tree: {top.get('class')}({left.get('function_name')}({inner.get('class')}(a, json), 'k'), 'v')")
c.done()
