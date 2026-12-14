"""P8 on the base: the app boots from db/schema_cache.yml with the version check off, so a column a
release adds is not an attribute until the dump is regenerated (UnknownAttributeError); a table missing
from the dump is read live; regenerating the dump (shiftctl schema-cache) makes the column an attribute."""

from _base import app_env, connect, sh, tree_copy
from _common import Verdict

v = Verdict("P8_base")
tree = tree_copy()
open(f"{tree}/db/migrate/20261205091000_add_p8_notes.rb", "w").write(
    'class AddP8Notes < Shift::SafeMigration\n  shift "0097-p8-notes"\n  phase :expand\n\n'
    '  def change\n    add_column :orders, :p8_notes, :text\n    create_table :p8_widgets do |t|\n      t.string :label\n    end\n  end\nend\n')
env = app_env("web", root=tree)
r = sh(["bin/rails", "db:migrate:up", "VERSION=20261205091000"], env=app_env("release", root=tree), cwd=tree)
v.check(r.returncode == 0, f"the release adds orders.p8_notes and table p8_widgets ({r.stderr[-200:] if r.returncode else 'ok'})")
probe = ('o = Order.first; begin; o.assign_attributes(p8_notes: "x"); puts "ATTR ok"; '
         'rescue ActiveModel::UnknownAttributeError => e; puts "ATTR #{e.class}: #{e.message}"; end; '
         'w = Class.new(ApplicationRecord) { self.table_name = "p8_widgets" }; puts "LIVE #{w.column_names.join(",")}"; '
         'puts "SELECT #{Order.where(id: o.id).to_sql[0, 60]}"')
r = sh(["bin/rails", "runner", probe], env=env, cwd=tree)
out = r.stdout
v.note(out.strip().replace("\n", " | ")[:400] + (r.stderr[-300:] if r.returncode else ""))
v.check("ATTR ActiveModel::UnknownAttributeError: unknown attribute 'p8_notes' for Order." in out,
        "with the stale dump, p8_notes is not an attribute of Order")
v.check("LIVE id,label" in out, "a table missing from the dump is read live")
v.check('SELECT "orders"."id"' in out, "queries name the dump's columns (enumerate_columns_in_select_statements)")
r = sh(["bin/shiftctl", "schema-cache"], env=dict(env), cwd=tree)
r = sh(["bin/rails", "runner", probe], env=env, cwd=tree)
v.check("ATTR ok" in r.stdout, f"after shiftctl schema-cache it is ({r.stdout.strip().splitlines()[:1]})")
with connect("db") as c:
    c.execute("alter table orders drop column p8_notes")
    c.execute("drop table p8_widgets")
    c.execute("delete from schema_migrations where version = '20261205091000'")
    c.execute("delete from shift_ledger where version = '20261205091000'")
v.done()
