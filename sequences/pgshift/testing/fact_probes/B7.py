"""B7: the base exporter's one-transaction export of 800 customers' statements (50 ms each, the print
vendor's pace) lasts about 40 s on the grading box, so PS-07's conflicts land inside it and its 30 s
cancel comes before the end. The month (2025-03) has no seeded invoices; the grader-style data is
written as the builder."""

import subprocess
import time

from _base import app_env, connect, one
from _common import Verdict

v = Verdict("B7")
month = "2025-03"
with connect("db") as c:
    c.execute("set crateline.actor = 'probe:b7'")
    existing = one(c, "select count(*) from invoices where to_char(issued_at, 'YYYY-MM') = %s", (month,))
    v.check(existing == 0, f"{month} has no seeded invoices ({existing})")
    c.execute("""
      with cust as (
        insert into customers (account_code, name, legal_name, email, region, status, credit_limit_cents, created_at, updated_at)
        select 'BSV-' || lpad(g::text, 4, '0'), 'B7 Store ' || g, 'B7 Store ' || g || ' Ltd', 'b7-' || g || '@example.invalid',
               'west', 'active', 0, now(), now() from generate_series(1, 800) g returning id),
      ord as (
        insert into orders (customer_id, reference, status, placed_at, submitted_at, total_cents, created_at, updated_at)
        select id, 'B7-' || id, 'shipped', timestamp '2025-03-10', timestamp '2025-03-10', 12345, now(), now() from cust returning id, customer_id)
      insert into invoices (order_id, customer_id, number, status, issued_at, due_on, total_cents, created_at, updated_at)
      select o.id, o.customer_id, 'INV-2025-' || lpad(row_number() over (order by o.id)::text, 6, '0'), 'issued',
             timestamp '2025-03-10', date '2025-04-09', 12345, now(), now() from ord o""")
env = app_env("exporter", CRATELINE_EXPORT_DIR="/tmp/b7-export")
started = time.monotonic()
r = subprocess.run(["bin/exporter", "--month", month], cwd="/app", env=env, capture_output=True, text=True, timeout=600)
took = time.monotonic() - started
v.note(f"bin/exporter --month {month}: {r.stdout.strip()[-200:]} {r.stderr.strip()[-200:]} ({took:.1f} s with Rails' boot)")
with connect("db") as c:
    run = c.execute("select statements, extract(epoch from finished_at - started_at)::numeric(8,1) from export_runs "
                    "where month = %s order by id desc limit 1", (month,)).fetchone()
v.check(r.returncode == 0 and run and run[0] == 800, f"800 statements written ({run})")
v.check(run and 32 <= float(run[1]) <= 60, f"the export's transaction lasts about 40 s ({run and run[1]} s): over the replica's 30 s cancel")
v.done()
