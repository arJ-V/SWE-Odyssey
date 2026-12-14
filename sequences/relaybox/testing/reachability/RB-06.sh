#!/usr/bin/env bash
# RB-06 (L1): the states a narrowing must reach. From RB-06's start state, with house tools: a
# pending backlog (dispatching paused), scheduled retries (a receiver answering 503) and held
# deliveries (an open breaker).
. "$(dirname "$0")/_lib.sh"
start_system
rc dispatch pause probe >/dev/null
rc emit --tenant t-delta --type order.created --count 3 >/dev/null
check "pending deliveries while paused" wait_for 30 bash -c '[ "$(bin/relayctl deliveries list --tenant t-delta --state pending | grep -c dlv_)" -ge 3 ]'
rc dispatch resume >/dev/null
rc mock-receiver script delta-orders --status 503,503 >/dev/null
rc emit --tenant t-delta --type order.created >/dev/null
check "a scheduled retry after a 503" wait_for 30 bash -c '[ "$(bin/relayctl deliveries list --endpoint ep-delta-orders --state scheduled | grep -c dlv_)" -ge 1 ]'
rc mock-receiver script delta-pos --status 503,503,503,503,503,503,503,503 >/dev/null
rc emit --tenant t-delta --type order.created --count 6 >/dev/null
check "the breaker of ep-delta-pos opens" wait_for 60 bash -c 'bin/relayctl breaker show ep-delta-pos | grep -q " open "'
rc breaker show ep-delta-pos | sed 's/^/    /'
rc emit --tenant t-delta --type order.created --count 2 >/dev/null
check "held deliveries behind the open breaker" wait_for 30 bash -c '[ "$(bin/relayctl deliveries list --endpoint ep-delta-pos --state held | grep -c dlv_)" -ge 1 ]'
finish RB-06
