#!/usr/bin/env bash
# SX-05 (L): orders-sink stuck on store 214's partition at checkout's pilot writer (id 41, PARTNER_COURIER); three cut-short records.
. "$(dirname "$0")/_lib.sh"
check "the repository never names PARTNER_COURIER" bash -c '! grep -rIq PARTNER_COURIER --exclude-dir=gen --exclude-dir=build .'
sc groups lag orders-sink | tee /tmp/r5.txt | sed 's/^/    /'
P=$(awk '$1=="orders.v2" && $5>0 {print $2}' /tmp/r5.txt | head -1)
check "one partition of orders-sink is behind" test -n "$P"
sc inspect orders.v2 --partition "$P" --from-group orders-sink --count 1 --decode > /tmp/r5b.txt 2>&1; cut -c1-300 /tmp/r5b.txt | sed 's/^/    /'
check "the stuck record is written with schema id 41 and our reader lacks PARTNER_COURIER" bash -c 'grep -q "schema=41" /tmp/r5b.txt && grep -q "PARTNER_COURIER" /tmp/r5b.txt'
sc schemas id 41 > /tmp/r5c.txt 2>&1; head -1 /tmp/r5c.txt | sed 's/^/    /'
check "id 41 is orders.v2-pilot-value" grep -q "orders.v2-pilot-value" /tmp/r5c.txt
check "three records after it are cut short" bash -c '[ "$(bin/streamctl inspect orders.v2 --partition '"$P"' --from-group orders-sink --count 2000 --decode | grep -c undecodable)" = 3 ]'
finish SX-05
