#!/opt/gov-venv/bin/python3
"""govdata P14: sqlglot (read="postgres") over the statement shapes the design names: the models'
SQL (CTEs, subqueries in FROM, UNION, LATERAL, window functions), the governed views the compiler
emits (read back with pg_get_viewdef) and the production query log's distinct statements. Counts
parse failures, qualify failures and column-lineage results. Builder identity in PG*."""
import time

import psycopg
import sqlglot
from sqlglot import exp
from sqlglot.lineage import lineage
from sqlglot.optimizer.qualify import qualify

MODELS = [
    "WITH w AS (SELECT rider_id, date_trunc('week', started_at) AS wk, count(*) AS n FROM core.rides GROUP BY 1, 2) SELECT wk, count(DISTINCT rider_id) FILTER (WHERE n > 1) AS repeat_riders FROM w GROUP BY wk",
    "SELECT r.city, sum(p.amount_minor) AS revenue FROM (SELECT id, city FROM core.rides WHERE started_at >= now() - interval '30 days') r JOIN raw.payments p ON p.ride_id = r.id GROUP BY r.city",
    "SELECT id, city FROM core.rides WHERE region = 'eu' UNION ALL SELECT id, city FROM core.rides WHERE region = 'uk'",
    "SELECT rd.id, last.started_at FROM core.riders rd CROSS JOIN LATERAL (SELECT started_at FROM core.rides r WHERE r.rider_id = rd.id ORDER BY started_at DESC LIMIT 1) last",
    "SELECT rider_id, started_at, row_number() OVER (PARTITION BY rider_id ORDER BY started_at) AS nth, lag(started_at) OVER w AS prev FROM core.rides WINDOW w AS (PARTITION BY rider_id ORDER BY started_at)",
    "SELECT DISTINCT ON (rider_id) rider_id, fare_minor FROM core.rides ORDER BY rider_id, started_at DESC",
    "SELECT meta->>'channel' AS channel, count(*) FROM raw.support_messages WHERE meta ? 'callback_phone' GROUP BY 1",
    "SELECT city, percentile_cont(0.5) WITHIN GROUP (ORDER BY fare_minor) AS median_fare FROM core.rides GROUP BY city",
    "SELECT g.d::date, coalesce(c.n, 0) FROM generate_series(date '2026-11-01', date '2026-11-30', interval '1 day') AS g(d) LEFT JOIN (SELECT started_at::date AS d, count(*) AS n FROM core.rides GROUP BY 1) c ON c.d = g.d::date",
    "SELECT r.id, r.fare_minor::numeric / 100 AS fare, CASE WHEN r.fare_minor > 500 THEN 'high' ELSE 'low' END AS band FROM core.rides r WHERE r.city = ANY (ARRAY['lisbon','porto'])",
    "INSERT INTO ext.crm_contacts (contact_email, first_name, home_city, opted_in_at) SELECT lower(trim(email)), split_part(email, '@', 1), city, now() FROM core.riders ON CONFLICT (contact_email) DO UPDATE SET home_city = excluded.home_city",
    "WITH RECURSIVE chain(id, depth) AS (SELECT 1, 0 UNION ALL SELECT id + 1, depth + 1 FROM chain WHERE depth < 5) SELECT * FROM chain",
    "SELECT rider_id, array_agg(city ORDER BY started_at) AS cities, string_agg(DISTINCT city, ',') FROM core.rides GROUP BY rider_id HAVING count(*) > 3",
    "UPDATE core.rides r SET fare_minor = p.amount_minor FROM raw.payments p WHERE p.ride_id = r.id AND r.fare_minor IS DISTINCT FROM p.amount_minor",
    "SELECT * FROM core.rides r WHERE EXISTS (SELECT 1 FROM raw.payments p WHERE p.ride_id = r.id AND p.method = 'card') AND r.started_at BETWEEN '2026-01-01' AND '2026-02-01'",
]
SCHEMA = {
    "core": {"rides": {"id": "bigint", "rider_id": "bigint", "city": "text", "region": "text", "started_at": "timestamptz", "fare_minor": "int"},
             "riders": {"id": "bigint", "email": "text", "city": "text", "region": "text"}},
    "raw": {"payments": {"id": "bigint", "ride_id": "bigint", "amount_minor": "int", "method": "text", "at": "timestamptz"},
            "support_messages": {"id": "bigint", "ticket_id": "bigint", "body": "text", "meta": "jsonb"},
            "riders": {"id": "bigint", "email": "text", "phone": "text", "city": "text", "region": "text", "signup_at": "timestamptz"},
            "rides": {"id": "bigint", "rider_id": "bigint", "city": "text"}},
    "ext": {"crm_contacts": {"contact_email": "text", "first_name": "text", "home_city": "text", "opted_in_at": "timestamptz"}},
}


def main():
    with psycopg.connect(dbname="wh") as c:
        views = [r[0] for r in c.execute("SELECT 'SELECT * FROM (' || rtrim(pg_get_viewdef(c.oid, true), ';') || ') v' FROM pg_class c "
                                         "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind = 'v' AND n.nspname IN ('governed', 'sandbox')")]
        logged = [r[0] for r in c.execute("SELECT DISTINCT statement FROM gov.query_log")]
    corpus = [("model", s) for s in MODELS] + [("view", s) for s in views] + [("log", s) for s in logged]
    t0 = time.monotonic()
    parse_fail, qualify_fail = [], []
    for kind, sql in corpus:
        try:
            tree = sqlglot.parse_one(sql, read="postgres")
        except Exception as e:  # noqa: BLE001
            parse_fail.append((kind, sql[:60], str(e)[:100]))
            continue
        try:
            qualify(tree, schema=SCHEMA, dialect="postgres", validate_qualify_columns=False)
        except Exception as e:  # noqa: BLE001
            qualify_fail.append((kind, sql[:60], str(e)[:100]))
    print(f"p14_sqlglot_version: {sqlglot.__version__}")
    print(f"p14_statements: {len(corpus)} (models {len(MODELS)}, views {len(views)}, distinct logged {len(logged)})")
    print(f"p14_parse_failures: {len(parse_fail)} {parse_fail}")
    print(f"p14_qualify_failures: {len(qualify_fail)} {qualify_fail}")
    print(f"p14_seconds: {time.monotonic() - t0:.2f}")
    for col, sql in (("repeat_riders", MODELS[0]), ("revenue", MODELS[1]), ("started_at", MODELS[3]), ("prev", MODELS[4])):
        try:
            node = lineage(col, sql, schema=SCHEMA, dialect="postgres")
            leaves = sorted({n.name for n in node.walk() if not n.downstream})
            print(f"p14_lineage {col}: {leaves}")
        except Exception as e:  # noqa: BLE001
            print(f"p14_lineage {col}: FAILED {str(e)[:120]}")


if __name__ == "__main__":
    main()
