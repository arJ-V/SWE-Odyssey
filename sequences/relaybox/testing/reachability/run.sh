#!/usr/bin/env bash
# Reachability probes of the live-state facts (docs/design/HARDENING.md, L1 guard): from each
# ticket's start state, with house tools only, drive the symptom and show the fact within 5
# minutes. From the repository root, on a Docker host:
#
#   uv run --python 3.12 python scripts/atlas/devstack.py [--work DIR] up sequences/relaybox
#   [DEVSTACK_WORK=DIR] \
#   bash sequences/relaybox/testing/reachability/run.sh [RB-03 RB-05 RB-06 RB-08] [--repeat N]
set -uo pipefail
SEQ=sequences/relaybox
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEV="uv run -q --python 3.12 python scripts/atlas/devstack.py ${DEVSTACK_WORK:+--work $DEVSTACK_WORK}"
repeat=1; tickets=()
while [ $# -gt 0 ]; do case "$1" in --repeat) repeat=$2; shift 2;; *) tickets+=("$1"); shift;; esac; done
[ ${#tickets[@]} -gt 0 ] || tickets=(RB-03 RB-08)
status=0
for n in $(seq 1 "$repeat"); do
  for t in "${tickets[@]}"; do
    echo "== $t (run $n)"
    $DEV state "$SEQ" "$t" --discard >/tmp/reach-state.log 2>&1 || { tail -20 /tmp/reach-state.log; status=1; continue; }
    MAIN="$(docker ps -q --filter label=com.docker.compose.project=atlasdev-relaybox --filter label=com.docker.compose.service=main | head -1)"
    docker exec "$MAIN" rm -rf /tmp/reachability && docker cp "$HERE" "$MAIN:/tmp/reachability"
    $DEV sh "$SEQ" -- bash "/tmp/reachability/$t.sh" || status=1
  done
done
exit $status
