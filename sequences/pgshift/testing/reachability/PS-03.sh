#!/usr/bin/env bash
# PS-03 (v2): (1) D1: production's balance cache is unlogged, so the replica cannot read it at all (0A000), and
# the primary says so; (2) the GET that writes (the invoice PDF stamps downloaded_at on the primary, the replica
# shows it a second later); (3) two web processes; (4) the replica's apply delay. From PS-03's start state,
# house tools only.
. "$(dirname "$0")/_lib.sh"
psql -X -qAt -h replica -p 5432 -c "SELECT count(*) FROM customer_balances" >/tmp/reach-d1.log 2>&1
sed 's/^/    replica: /' /tmp/reach-d1.log
check "D1: the replica refuses the balance cache (unlogged)" grep -q "unlogged relations during recovery" /tmp/reach-d1.log
check "D1: the primary shows customer_balances as unlogged" test "$(psql -X -qAt -c "SELECT relpersistence FROM pg_class WHERE oid = 'customer_balances'::regclass")" = u
sc up >/tmp/reach-up.log 2>&1 || { cat /tmp/reach-up.log; exit 2; }
bin/shiftctl status > /tmp/reach-status 2>&1
check "two web processes (web.0 and web.1)" grep -q "web.1  pid .* running" /tmp/reach-status
inv=$(psql -X -qAt -c "SELECT i.id FROM invoices i JOIN customers c ON c.id = i.customer_id WHERE c.account_code = 'ALD-0001' ORDER BY i.id DESC LIMIT 1")
sc lag pause >/dev/null 2>&1
curl -s -o /dev/null -H 'Authorization: Bearer ck_alder_dev' "localhost:3000/api/v1/invoices/$inv/pdf"
p=$(psql -X -qAt -c "SELECT downloaded_at IS NOT NULL AND downloaded_at > now() - interval '1 minute' FROM invoices WHERE id = $inv")
r=$(psql -X -qAt -h replica -p 5432 -c "SELECT coalesce(downloaded_at > now() - interval '1 minute', false) FROM invoices WHERE id = $inv")
sc lag resume >/dev/null 2>&1
echo "    PDF download: primary stamped $p, paused replica $r"
check "the GET that writes: stamped on the primary, not yet on the paused replica" test "$p/$r" = "t/f"
bin/shiftctl lag status > /tmp/reach-lag 2>&1; sed 's/^/    /' /tmp/reach-lag
check "shiftctl lag status shows the apply delay" grep -q "recovery_min_apply_delay 1s" /tmp/reach-lag
finish PS-03
