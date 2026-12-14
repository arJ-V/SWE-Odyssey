"""P19: json_serialize_sql() returns DuckDB's parse tree of a SELECT as JSON, for the shapes the base
models use (CTEs, qualify, windows, FILTER, GROUP BY ALL, joins with USING, subqueries, UNION, ->>,
lists, CASE, intervals); query_location is a character offset, so a finding can name a line. A
statement that is not a SELECT is reported as an error. (The full check, every compiled base model
through ducklint's own parser, is in the base probe: ducklint parses every model or reports H0-parse.)"""
import json

from _common import Checks, duck

c = Checks("P19")
con = duck()
STATEMENTS = {
    "cte+qualify": "with s as (select * from \"__source__tallybird__invoices\") select invoice_id from s "
                   "qualify row_number() over (partition by invoice_id order by _revision desc) = 1",
    "join using, filter, group by all": "select a.month, count(*) filter (where b.x > 1) as n from a join b using (k) group by all",
    "union, subquery, in": "select 1 as x union all select x from t where x in (select y from u)",
    "json ->>, list, case": "select json->>'account_id' as account_id, [1, 2] as l, case when x then 1 else 0 end as c from j",
    "interval, date_trunc, cast": "select date_trunc('month', ts) + interval 1 month as m, cast(a as decimal(18,2)) as d from t",
    "lateral generate_series": "select g.d from t, generate_series(t.a, t.b, interval 1 day) g(d)",
    "wall clock": "select current_date as d, now() as n, current_timestamp as t, today() as y, get_current_timestamp() as g",
}
for name, sql in STATEMENTS.items():
    tree = json.loads(con.execute("select json_serialize_sql(?)", [sql]).fetchone()[0])
    ok = tree.get("error") is False and tree["statements"][0]["node"]["type"] in ("SELECT_NODE", "SET_OPERATION_NODE")
    c.check(ok, f"{name}: {'parsed' if ok else tree.get('error_message', '')[:120]}")
tree = json.loads(con.execute("select json_serialize_sql(?)", ["select\n  1 as a,\n  bad_fn(x) as b\nfrom t"]).fetchone()[0])
loc = tree["statements"][0]["node"]["select_list"][1]["query_location"]
c.check(loc == len("select\n  1 as a,\n  "), f"query_location is a character offset ({loc})")
clock = json.loads(con.execute("select json_serialize_sql(?)", [STATEMENTS["wall clock"]]).fetchone()[0])
items = clock["statements"][0]["node"]["select_list"]
c.note("wall clock forms: " + ", ".join(f"{i.get('class')}:{i.get('function_name') or i.get('column_names')}" for i in items))
bad = json.loads(con.execute("select json_serialize_sql(?)", ["create table x as select 1"]).fetchone()[0])
c.check(bad.get("error") is True, f"a non-SELECT statement: error {bad.get('error_message', '')[:100]}")
c.done()
