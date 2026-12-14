#!/usr/bin/env bash
# B1 and B3 on the platform itself: the controller's reset (restart of db, replica and pgbouncer, each
# healthy by a check that ran after the restart; then a new builder identity, which the hook issues on
# db, waits for on the replica and writes into PgBouncer's auth file), five times, timed by devstack.
set -uo pipefail
SEQ="$1"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
worst=0; times=()
for i in 1 2 3 4 5; do
    t0=$(date +%s.%N)
    (cd "$ROOT" && uv run --python 3.12 python scripts/atlas/devstack.py reset "$SEQ") >/dev/null 2>&1 || { echo "  FAIL reset $i"; echo "B1_platform: DOES NOT HOLD"; exit 1; }
    t=$(awk -v a="$(date +%s.%N)" -v b="$t0" 'BEGIN { printf "%.1f", a - b }')
    times+=("$t")
    worst=$(awk -v a="$t" -v b="$worst" 'BEGIN { print (a > b) ? a : b }')
done
echo "  ..   five platform resets (devstack reset: controller restart, health, builder identity on db, replica and PgBouncer), seconds: ${times[*]}"
if awk -v w="$worst" 'BEGIN { exit !(w < 60) }'; then echo "  ok   each under 60 s"; echo "B1_platform: holds"; else echo "B1_platform: DOES NOT HOLD"; exit 1; fi
