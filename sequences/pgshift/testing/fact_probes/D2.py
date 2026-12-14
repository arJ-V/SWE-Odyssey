"""D2: the audit trail's actor strings at the base: a request's changes carry key:<api key id>, a job's
job:<job class>, a backfill's shift:<shift id> (from crateline.actor, session-level for requests and
jobs, SET LOCAL per batch for backfills)."""

import os
import time

from _base import app_env, connect, down, http, one, sh, tree_copy, up
from _common import Verdict

v = Verdict("D2")
up()
try:
    with connect("db") as c:
        key_id = one(c, "select id from api_keys where label = 'alder-dev'")
        product = one(c, "select min(id) from products")
    status, body, _ = http("POST", 3000, "/api/v1/orders", "ck_alder_dev", {"order": {"reference": f"D2-{os.getpid()}"}})
    oid = body["data"]["id"]
    http("POST", 3000, f"/api/v1/orders/{oid}/lines", "ck_alder_dev", {"line": {"product_id": product, "quantity": 2}})
    http("POST", 3001, f"/api/v1/orders/{oid}/submit", "ck_alder_dev")
    time.sleep(3)
    with connect("db") as c:
        order_actors = {r[0] for r in c.execute("select actor from audit.audit_events where subject_table = 'orders' and subject_id = %s", (oid,))}
        inv = one(c, "select id from invoices where order_id = %s", (oid,))
        invoice_actors = {r[0] for r in c.execute("select actor from audit.audit_events where subject_table = 'invoices' and subject_id = %s", (inv,))}
    v.check(order_actors == {f"key:{key_id}"}, f"the order's events name the request's key: {order_actors}")
    v.check(invoice_actors == {"job:IssueInvoiceJob"}, f"the invoice issued by the worker names the job: {invoice_actors}")
finally:
    down()

# a backfill in a scratch copy of the base: an expand and a backfill of one shift, released one migration at a time
tree = tree_copy()
open(f"{tree}/db/migrate/20261205090000_add_d2_marker.rb", "w").write(
    'class AddD2Marker < Shift::SafeMigration\n  shift "0098-d2-marker"\n  phase :expand\n\n'
    '  def change\n    add_column :customers, :d2_marker, :text\n  end\nend\n')
open(f"{tree}/db/migrate/20261205090100_fill_d2_marker.rb", "w").write(
    'class FillD2Marker < Shift::SafeMigration\n  shift "0098-d2-marker"\n  phase :backfill\n  disable_ddl_transaction!\n\n'
    '  def up\n    backfill_in_batches :customers, set: "d2_marker = account_code", where: "d2_marker IS NULL", batch: 25\n  end\nend\n')
with connect("db") as c:
    mark = one(c, "select max(id) from audit.audit_events")
for version in ("20261205090000", "20261205090100"):
    r = sh(["bin/rails", "db:migrate:up", f"VERSION={version}"], env=app_env("release", root=tree), cwd=tree)
    v.check(r.returncode == 0, f"{version} applied by the app's runner ({r.stdout.strip().splitlines()[-1:] if r.returncode == 0 else r.stderr[-300:]})")
with connect("db") as c:
    rows = c.execute("select actor, count(*) from audit.audit_events where id > %s and subject_table = 'customers' group by 1", (mark,)).fetchall()
    customers = one(c, "select count(*) from customers")
    c.execute("alter table customers drop column d2_marker")
    c.execute("delete from schema_migrations where version in ('20261205090000', '20261205090100')")
    c.execute("delete from shift_ledger where version in ('20261205090000', '20261205090100')")
v.check(rows == [("shift:0098-d2-marker", customers)], f"each backfilled row has one event naming the shift: {rows} ({customers} customers)")
v.done()
