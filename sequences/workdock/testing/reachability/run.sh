#!/usr/bin/env bash
# Reachability probes of the hardening's experiment-only facts (docs/design/HARDENING.md, L1 guard):
# from each ticket's start state, with house tools only, drive the symptom and show the fact within 5
# minutes. From the repository root, on a Docker host with the dev stack up
# (uv run --python 3.12 python scripts/atlas/devstack.py up sequences/workdock):
#
#   bash sequences/workdock/testing/reachability/run.sh [WD-03 WD-04 ...] [--repeat N]
set -uo pipefail
SEQ=sequences/workdock
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEV="uv run -q --python 3.12 python scripts/atlas/devstack.py"
repeat=1; tickets=()
while [ $# -gt 0 ]; do case "$1" in --repeat) repeat=$2; shift 2;; *) tickets+=("$1"); shift;; esac; done
[ ${#tickets[@]} -gt 0 ] || tickets=(WD-02 WD-03 WD-04 WD-05 WD-06 WD-07 WD-08)
status=0
for n in $(seq 1 "$repeat"); do
  for t in "${tickets[@]}"; do
    echo "== $t (run $n)"
    $DEV state "$SEQ" "$t" --discard > /tmp/reach-state.log 2>&1 || { tail -20 /tmp/reach-state.log; status=1; continue; }
    main="$(docker ps -q --filter label=com.docker.compose.project=atlasdev-workdock --filter label=com.docker.compose.service=main | head -1)"
    docker exec "$main" rm -rf /tmp/reachability
    docker cp "$HERE" "$main:/tmp/reachability" > /dev/null
    docker exec "$main" chmod -R a+rX /tmp/reachability
    $DEV sh "$SEQ" -- bash "/tmp/reachability/$t.sh" || status=1
  done
done
exit $status
