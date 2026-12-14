#!/usr/bin/env bash
# Reachability probes of the live-state facts (docs/design/HARDENING.md, L1 guard): from each
# ticket's start state, with house tools only, show the fact within 5 minutes. From the repository
# root, on a Docker host, after `devstack.py --name sxdev up sequences/streamyard`:
#
#   bash sequences/streamyard/testing/reachability/run.sh [SX-02 SX-03 SX-04 SX-05 SX-06 SX-07 SX-08]
set -uo pipefail
SEQ=sequences/streamyard
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEV="python3.12 scripts/atlas/devstack.py --name ${DEVSTACK_NAME:-sxdev}"
tickets=("$@")
[ ${#tickets[@]} -gt 0 ] || tickets=(SX-02 SX-03 SX-04 SX-05 SX-06 SX-07 SX-08)
status=0
for t in "${tickets[@]}"; do
  echo "== $t"
  $DEV state "$SEQ" "$t" --discard >/tmp/reach-state.log 2>&1 || { tail -20 /tmp/reach-state.log; status=1; continue; }
  MAIN="$(docker ps -q --filter label=com.docker.compose.service=main --filter name=${DEVSTACK_NAME:-sxdev} | head -1)"
  docker exec "$MAIN" rm -rf /tmp/reachability && docker cp "$HERE" "$MAIN:/tmp/reachability"
  $DEV sh "$SEQ" -- bash "/tmp/reachability/$t.sh" || status=1
done
exit $status
