#!/usr/bin/env bash
# Reachability probes of the live-state facts (docs/design/HARDENING.md, L1 guard): from each ticket's start
# state, with house tools only, drive the symptom and show the fact within 5 minutes. On the Docker host,
# from the repository root, after `devstack.py up sequences/pgshift`:
#
#   bash sequences/pgshift/testing/reachability/run.sh [PS-03 PS-04 PS-05 PS-06 PS-07 PS-08] [--repeat N]
set -uo pipefail
SEQ=sequences/pgshift
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEV="uv run -q --python 3.12 python scripts/atlas/devstack.py ${DEVSTACK_WORK:+--work $DEVSTACK_WORK}"
repeat=1; tickets=()
while [ $# -gt 0 ]; do case "$1" in --repeat) repeat=$2; shift 2;; *) tickets+=("$1"); shift;; esac; done
[ ${#tickets[@]} -gt 0 ] || tickets=(PS-03 PS-04 PS-05 PS-06 PS-07 PS-08)
status=0
for n in $(seq 1 "$repeat"); do
  for t in "${tickets[@]}"; do
    echo "== $t (run $n)"
    $DEV state "$SEQ" "$t" --discard >/tmp/reach-state.log 2>&1 || { tail -20 /tmp/reach-state.log; status=1; continue; }
    MAIN="$(docker ps -q --filter label=com.docker.compose.project=atlasdev-pgshift --filter label=com.docker.compose.service=main | head -1)"
    docker exec "$MAIN" rm -rf /tmp/reachability && docker cp "$HERE" "$MAIN:/tmp/reachability"
    $DEV sh "$SEQ" -- bash "/tmp/reachability/$t.sh" || status=1
    $DEV state "$SEQ" "$t" --discard >/dev/null 2>&1
  done
done
exit $status
