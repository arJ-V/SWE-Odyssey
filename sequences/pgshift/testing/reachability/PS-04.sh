#!/usr/bin/env bash
# PS-04 (L1): (1) the version running keeps writing during a release: a column added and backfilled
# while it serves goes stale on its next write; (2) the version running names every column its schema
# dump lists, so a contract that drops one breaks it at once. From PS-04's start state, house tools only.
. "$(dirname "$0")/_lib.sh"
sc up >/tmp/reach-up.log 2>&1 || { cat /tmp/reach-up.log; exit 2; }
id=$(psql -X -qAt -c "SELECT id FROM customers WHERE account_code = 'ALD-0001'")
migration add_reach_copy 0991-reach-copy expand "    add_column :customers, :reach_copy, :text" >/dev/null
migration fill_reach_copy 0991-reach-copy backfill \
  "    backfill_in_batches :customers, set: \"reach_copy = name\", where: \"reach_copy IS DISTINCT FROM name\"" "  disable_ddl_transaction!" >/dev/null
sc release >/tmp/reach-release.log 2>&1
check "the release applied while the app served" grep -q "migration(s) applied" /tmp/reach-release.log
curl -s -X PATCH -H 'Authorization: Bearer ck_alder_dev' -H 'Content-Type: application/json' \
  -d '{"customer": {"name": "Alder Reach"}}' localhost:3000/api/v1/customers/$id >/dev/null
row=$(psql -X -qAt -c "SELECT name || ' | ' || coalesce(reach_copy, '') FROM customers WHERE id = $id")
echo "  after the running version's write: name | backfilled copy = $row"
check "the running version's write did not reach the backfilled column" test "$row" != "Alder Reach | Alder Reach"
migration add_reach_x 0992-reach-x expand "    add_column :customers, :reach_x, :text" >/dev/null
sc release >/tmp/reach-release.log 2>&1; sc schema-cache >/dev/null; sc down >/dev/null; sc up >/dev/null
s1=$(get_time ck_alder_dev 3000 /api/v1/customers/$id)
migration drop_reach_x 0992-reach-x contract "    remove_column :customers, :reach_x" >/dev/null
sc release >>/tmp/reach-release.log 2>&1
s2=$(get_time ck_alder_dev 3000 /api/v1/customers/$id)
echo "  GET /customers/$id before the contract: $s1; after it: $s2"
grep -h "UndefinedColumn" log/web.*.log | head -1 | cut -c1-160 | sed 's/^/    /'
check "the version that knew the dropped column fails once the contract ran" test "${s2%% *}" = 500
# v2, D2: the data team's view depends on customers.name, and a contract that drops it fails (2BP01).
psql -X -qAt -c "SELECT DISTINCT v.oid::regclass FROM pg_depend d JOIN pg_rewrite r ON r.oid = d.objid JOIN pg_class v ON v.oid = r.ev_class
  JOIN pg_attribute a ON a.attrelid = d.refobjid AND a.attnum = d.refobjsubid WHERE d.refobjid = 'customers'::regclass AND a.attname = 'name'" > /tmp/reach-dep
sed 's/^/    depends on customers.name: /' /tmp/reach-dep
check "D2: a view depends on customers.name" grep -q invoice_ledger /tmp/reach-dep
psql -X -q -c "BEGIN; ALTER TABLE customers DROP COLUMN name; ROLLBACK;" >/tmp/reach-drop 2>&1
check "D2: dropping customers.name fails naming the view" grep -q "invoice_ledger" /tmp/reach-drop
finish PS-04
