#!/usr/bin/env bash
# SX-04 (pressure): orders-json-sink's backlog: 311 messages, 37 of them cancellations.
. "$(dirname "$0")/_lib.sh"
sc groups list --topic orders.json | sed 's/^/    /'
check "orders-json-sink is 311 behind" bash -c 'bin/streamctl groups lag orders-json-sink | grep -q "total lag 311"'
check "the backlog holds 37 cancellations" bash -c '[ "$(bin/streamctl inspect orders.json --from-group orders-json-sink --count 400 --decode | grep -c "\"type\":\"cancelled\"")" = 37 ]'
check "store-daily reads orders.json too and is at its end" bash -c 'bin/streamctl groups lag store-daily | grep -E "^orders.json" | awk "{s+=\$5} END {exit s!=0}"'
finish SX-04
