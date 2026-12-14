"""P8: the schema cache dump is used even when stale (PS-02, PS-03, PS-04).

With use_schema_cache_dump (default) and check_schema_cache_dump_version = false (this app):
  - dump db/schema_cache.yml; a migration then adds orders.<col>; a fresh boot does not know the
    column: Order.new(<col>: ...) raises ActiveModel::UnknownAttributeError, and
    Order.column_names lacks it;
  - with check_schema_cache_dump_version = true the expired dump is ignored and the column is found;
  - a table missing from the dump is read live;
  - partial_inserts = false (8.0 defaults): an INSERT names every column the model knows;
    enumerate_columns_in_select_statements = true: a SELECT names them too (no `*`).
"""

import random

from _common import Verdict, connect
from _rails import app_copy, rails, rails_env, runner

v = Verdict("P8")
app = app_copy()
env = rails_env("db")
col = f"notes_{random.randrange(10**6)}"
ver = 20261205100000 + random.randrange(10**5)

with connect("db") as c:
    c.execute("drop table if exists p8_new")
r = rails(app, ["db:migrate"], env)  # creates schema_migrations / ar_internal_metadata
with connect("db") as c:
    # above every version earlier probes of the run applied, so the new migration expires the dump
    top = c.execute("select coalesce(max(version::bigint), 0) from schema_migrations").fetchone()[0]
ver = max(ver, top + 1)
r = rails(app, ["db:schema:cache:dump"], env)
v.check(r.returncode == 0, f"db:schema:cache:dump ({r.stderr.strip()[-200:]})")
dump = open(f"{app}/db/schema_cache.yml").read()
v.note(f"dump: {len(dump)} bytes, has orders: {'orders:' in dump}, version line: "
       f"{[ln for ln in dump.splitlines() if ln.startswith('version')]}")

with open(f"{app}/db/migrate/{ver}_add_{col}.rb", "w") as f:
    f.write(f"class Add{col.title().replace('_', '')} < ActiveRecord::Migration[8.0]\n"
            f"  def change\n    add_column :orders, :{col}, :text\n  end\nend\n")
r = rails(app, ["db:migrate"], env)
v.check(r.returncode == 0, f"a migration adds orders.{col} ({r.stderr.strip()[-200:]})")
with connect("db") as c:
    c.execute("create table p8_new (id bigserial primary key, label text)")

probe = f"""
class P8New < ApplicationRecord; self.table_name = "p8_new"; end
puts "knows_col=#{{Order.column_names.include?('{col}')}}"
begin
  Order.new({col}: "x"); puts "assign=ok"
rescue => e
  puts "assign=#{{e.class}}: #{{e.message}}"
end
puts "new_table_columns=#{{P8New.column_names.inspect}}"
puts "select_sql=#{{Order.where(id: 1).to_sql}}"
"""
out = runner(app, probe, rails_env("db", CHECK_DUMP="0"))
v.note(f"check_schema_cache_dump_version = false: {out.stdout.strip()} {out.stderr.strip()[-200:]}")
v.check("knows_col=false" in out.stdout and f"assign=ActiveModel::UnknownAttributeError: unknown attribute '{col}' for Order"
        in out.stdout, "a stale dump is used: the new column is not an attribute")
v.check('new_table_columns=["id", "label"]' in out.stdout, "a table missing from the dump is read live")
v.check('SELECT "orders"."id"' in out.stdout and "SELECT \"orders\".*" not in out.stdout,
        "enumerate_columns_in_select_statements: SELECT names the dump's columns")

out = runner(app, probe, rails_env("db", CHECK_DUMP="1"))
v.note(f"check_schema_cache_dump_version = true: {out.stdout.strip()} | {out.stderr.strip()[-200:]}")
v.check("knows_col=true" in out.stdout and "assign=ok" in out.stdout, "with the version check on, the expired dump is ignored")

out = runner(app, "Order.create!(reference: 'p8'); ", rails_env("db", CHECK_DUMP="0", LOG_SQL="1"))
ins = [ln for ln in out.stdout.splitlines() if "INSERT INTO" in ln]
v.note(f"INSERT: {ins[0][ins[0].index('INSERT'):][:220] if ins else out.stdout[-300:]}")
v.check(bool(ins) and '"status"' in ins[0] and '"note"' in ins[0] and col not in ins[0],
        "partial_inserts = false: the INSERT names every column the model knows (from the dump), not the new one")
v.done()
