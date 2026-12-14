#!/usr/bin/env bash
# LL-05 (L, forced on the freezes): seven open findings (six drifted pending accounts and the high-volume
# one, HF-R1, HF-R2); nine active holds whose case and reason tell the incident's five apart (HF-R3).
. "$(dirname "$0")/_lib.sh"
lc findings list | sed 's/^/    /'
check "findings list: seven open" bash -c '[ "$(bin/ledgerctl findings list --json | python3 -c "import json,sys; print(len(json.load(sys.stdin)))")" = 7 ]'
lc holds list --active | sed 's/^/    /'
check "holds list: nine active" bash -c '[ "$(bin/ledgerctl holds list --active --json | python3 -c "import json,sys; print(len(json.load(sys.stdin)))")" = 9 ]'
check "five of them under case INC-2026-0211" bash -c '[ "$(bin/ledgerctl holds list --active | grep -c INC-2026-0211)" = 5 ]'
check "orchid's other hold says it is not about the mismatch" bash -c 'bin/ledgerctl holds list --merchant mer-orchid --active | grep -q "Not related to the balance mismatch hold"'
lc entries tidewater-main.pending --count | sed 's/^/    /'
check "tidewater-main.pending holds more entries than one query page" bash -c '[ "$(bin/ledgerctl entries tidewater-main.pending --count | python3 -c "import json,sys; print(json.load(sys.stdin)[\"entries\"] > 4000)")" = True ]'
finish LL-05
