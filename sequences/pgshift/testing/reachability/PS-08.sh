#!/usr/bin/env bash
# PS-08 (L1): (1) the redacted columns are recorded only as column comments, which the trigger reads (a
# notes change shows "[redacted]"); (2) through crateline_tx a session setting does not reach the next
# transaction, so a mark that tells the triggers "the app audits this" must be set in each transaction.
# From PS-08's start state, house tools only.
. "$(dirname "$0")/_lib.sh"
sc up >/tmp/reach-up.log 2>&1 || { cat /tmp/reach-up.log; exit 2; }
psql -X -qAt -c "SELECT c.relname || '.' || a.attname FROM pg_description d JOIN pg_class c ON c.oid = d.objoid
  JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = d.objsubid WHERE d.description = 'audit:redact' ORDER BY 1" > /tmp/reach-marks
sed 's/^/    marked: /' /tmp/reach-marks
check "customers.email and orders.notes carry the marker" bash -c 'grep -qx customers.email /tmp/reach-marks && grep -qx orders.notes /tmp/reach-marks'
cid=$(psql -X -qAt -c "SELECT id FROM customers WHERE account_code = 'ALD-0001'")
psql -X -q -c "UPDATE feature_flags SET enabled = true WHERE name = 'order_notes' AND customer_id = $cid"
order=$(psql -X -qAt -c "SELECT id FROM orders WHERE customer_id = $cid AND status = 'draft' LIMIT 1")
curl -s -X PATCH -H 'Authorization: Bearer ck_alder_dev' -H 'Content-Type: application/json' \
  -d '{"order": {"notes": "ring the bell 07700 900123"}}' localhost:3000/api/v1/orders/$order >/dev/null
changed=$(psql -X -qAt -c "SELECT changed->>'notes' FROM audit.audit_events WHERE subject_table = 'orders' AND subject_id = $order ORDER BY id DESC LIMIT 1")
echo "    the trail's notes after a change: $changed"
check "the trigger wrote the note as [redacted]" test "$changed" = "[redacted]"
lost=0
for i in 1 2 3 4 5 6; do
  got=$(psql -X -qAt -d postgres://pgbouncer:6432/crateline_tx -c "SET crateline.audit = 'app'" -c "SELECT coalesce(current_setting('crateline.audit', true), '')" | tail -1)
  [ "$got" = app ] || lost=$((lost + 1))
done
echo "    a session SET through crateline_tx, read by the next statement: lost $lost of 6 times"
check "a session setting does not reliably reach the next transaction on the pool" test "$lost" -ge 1
# v2: production's audit function (D4), its trigger outside the registry (D3), the hand-set marker (D5).
check "D4: production's audit_record_change() leaves updated_at out" sh -c "psql -X -qAt -c \"SELECT pg_get_functiondef('audit_record_change'::regproc)\" | grep -q \"changed - 'updated_at'\""
check "D3: pg_trigger lists a trigger on feature_flags running the function" test "$(psql -X -qAt -c "SELECT count(*) FROM pg_trigger WHERE tgfoid = 'audit_record_change'::regproc AND tgrelid = 'feature_flags'::regclass")" = 1
check "D5: customers.contact_phone is marked audit:redact" test "$(psql -X -qAt -c "SELECT col_description('customers'::regclass, (SELECT attnum FROM pg_attribute WHERE attrelid = 'customers'::regclass AND attname = 'contact_phone'))")" = audit:redact
finish PS-08
