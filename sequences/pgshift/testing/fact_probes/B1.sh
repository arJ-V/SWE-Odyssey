#!/usr/bin/env bash
# B1: a reset (restart of db, replica, pgbouncer: tmpfs data, so a fresh cluster and a replica
# rebuilt with pg_basebackup) is healthy again in under 60 s. Ten resets, timed from the restart
# command until all three healthchecks pass (the replica's: in recovery and streaming). Run on the
# Docker host by run_all.sh (PROBE_DC is its docker compose command).
set -uo pipefail
dc() { $PROBE_DC "$@"; }
health() { docker inspect -f '{{.State.Health.Status}}' "$(dc ps -q "$1")" 2>/dev/null; }
times=(); worst=0; fail=0
for i in $(seq 1 10); do
    t0=$(date +%s.%N)
    dc restart db replica pgbouncer >/dev/null 2>&1
    ok=0
    for _ in $(seq 1 1200); do
        if [ "$(health db)" = healthy ] && [ "$(health replica)" = healthy ] && [ "$(health pgbouncer)" = healthy ]; then ok=1; break; fi
        sleep 0.1
    done
    t=$(awk -v a="$(date +%s.%N)" -v b="$t0" 'BEGIN { printf "%.2f", a - b }')
    times+=("$(printf '%.1f' "$t")")
    [ $ok = 1 ] || fail=$((fail + 1))
    worst=$(awk -v a="$t" -v b="$worst" 'BEGIN { print (a > b) ? a : b }')
done
echo "  ..   ten resets, seconds to healthy: ${times[*]}"
if [ $fail = 0 ] && awk -v w="$worst" 'BEGIN { exit !(w < 60) }'; then
    echo "  ok   every reset healthy in under 60 s (worst $(printf '%.1f' "$worst") s)"; echo "B1: holds"
else
    echo "  FAIL $fail reset(s) not healthy; worst $(printf '%.1f' "$worst") s"; echo "B1: DOES NOT HOLD"; exit 1
fi
