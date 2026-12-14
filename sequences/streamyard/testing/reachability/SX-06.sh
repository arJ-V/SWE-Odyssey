#!/usr/bin/env bash
# SX-06 (L): W03 was Dublin's until 2026-10-01; 277 old Dublin levels remain under W03; 61 withdrawn at Dublin under W11.
. "$(dirname "$0")/_lib.sh"
check "the repository never names W03 or W11" bash -c '! grep -rIqE "W03|W11" --exclude-dir=gen --exclude-dir=build .'
sc ops list | grep -i stock | sed 's/^/    /'
check "the ledger shows RTM1 taking W03 from Dublin" bash -c 'bin/streamctl ops list | grep -q "RTM1 takes stock code W03"'
check "277 W03 levels were counted before 2026-10-01" bash -c '[ "$(bin/streamctl inspect inventory.state --key-prefix W03: --decode --count 0 | grep -oE "\"as_of\":\"2026-0[89]" | wc -l)" = 277 ]'
check "61 W11 keys are tombstones" bash -c '[ "$(bin/streamctl inspect inventory.state --key-prefix W11: --tombstones --count 0 | grep -c tombstone)" = 61 ]'
finish SX-06
