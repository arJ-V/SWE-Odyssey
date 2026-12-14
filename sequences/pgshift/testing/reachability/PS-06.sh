#!/usr/bin/env bash
# PS-06 (L1): (1) GETs hang on the replica, not the primary: a release's replayed lock waits behind a long
# replica read and new replica reads queue behind it, while `shiftctl locks` shows nothing; (2) the
# replica's settings as deployed. From PS-06's start state, house tools only.
. "$(dirname "$0")/_lib.sh"
sc up >/tmp/reach-up.log 2>&1 || { cat /tmp/reach-up.log; exit 2; }
order=$(psql -X -qAt -c "SELECT o.id FROM orders o JOIN customers c ON c.id = o.customer_id WHERE c.account_code = 'COR-0003' LIMIT 1")
sc hold snapshot orders --replica --seconds 15 >/tmp/reach-hold.log 2>&1 &
sleep 1
migration add_reach_pri 0994-reach-pri expand "    add_column :orders, :reach_pri, :text" >/dev/null
sc release >/tmp/reach-release.log 2>&1
check "the replica's replay waits for ACCESS EXCLUSIVE on orders (pg_locks on the replica)" wait_for 10 replayed_lock_waits orders
( get_time ck_corvid_dev 3000 /api/v1/orders/$order > /tmp/reach-get ) &
sleep 2
sc locks > /tmp/reach-locks 2>&1
psql -X -qAt -h replica -p 5432 -c "SELECT mode || ' granted=' || granted FROM pg_locks WHERE relation = 'orders'::regclass" > /tmp/reach-replica
wait
sed 's/^/    shiftctl locks: /' /tmp/reach-locks | head -2
sed 's/^/    replica locks on orders: /' /tmp/reach-replica | sort | uniq -c
echo "    a cold GET of an order during the release: $(cat /tmp/reach-get)"
check "shiftctl locks shows no wait on the primary" grep -q "0 session(s) waiting" /tmp/reach-locks
check "the cold GET waited over 5 s" awk '{ exit !($2 > 5) }' /tmp/reach-get
for s in max_standby_streaming_delay hot_standby_feedback recovery_min_apply_delay; do
  echo "    replica $s = $(psql -X -qAt -h replica -p 5432 -c "SHOW $s")"
done
check "the replica waits 30 s before canceling a conflicting read" test "$(psql -X -qAt -h replica -p 5432 -c 'SHOW max_standby_streaming_delay')" = 30s
# v2: replay is serial: while the replica waits for the replayed lock, a change to another table is not applied.
sc hold snapshot orders --replica --seconds 15 >/tmp/reach-hold2.log 2>&1 &
sleep 2
migration add_reach_stall 0995-reach-stall expand "    add_column :orders, :reach_stall, :text" >/dev/null
timeout 60 bin/shiftctl release >/tmp/reach-release2.log 2>&1
note="stall-$RANDOM"
psql -X -q -c "UPDATE customers SET contact_name = '$note' WHERE account_code = 'DUN-0004'"
sleep 4
seen=$(psql -X -qAt -h replica -p 5432 -c "SELECT contact_name FROM customers WHERE account_code = 'DUN-0004'")
wait
check "a customer change made during the stall is not on the replica 4 s later" test "$seen" != "$note"
finish PS-06
