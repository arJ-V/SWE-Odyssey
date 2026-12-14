#!/usr/bin/env bash
# Reachability probes of the live-system facts (docs/design/HARDENING.md, L1 guard): from each
# ticket's start state, with house tools only, drive the symptom and show the fact within 5 minutes.
# From the repository root, on a Docker host:
#
#   uv run --python 3.12 python scripts/atlas/devstack.py up sequences/gatekeep
#   bash sequences/gatekeep/testing/reachability/run.sh [GK-02 ... GK-08] [--repeat N]
set -uo pipefail
SEQ=sequences/gatekeep
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEV="uv run -q --python 3.12 python scripts/atlas/devstack.py"
FP=/var/cache/gatekeep/target/x86_64-unknown-linux-musl/debug/.fingerprint
repeat=1; tickets=()
while [ $# -gt 0 ]; do case "$1" in --repeat) repeat=$2; shift 2;; *) tickets+=("$1"); shift;; esac; done
[ ${#tickets[@]} -gt 0 ] || tickets=(GK-02 GK-03 GK-04 GK-05 GK-06 GK-07 GK-08)
status=0
for n in $(seq 1 "$repeat"); do
  for t in "${tickets[@]}"; do
    echo "== $t (run $n)"
    MAIN="$(docker ps -q --filter label=com.docker.compose.project=atlasdev-gatekeep --filter label=com.docker.compose.service=main | head -1)"
    # The step's tree is unpacked with the base's old mtimes, so a workspace crate built from another
    # state can look fresh to Cargo: drop the workspace crates' fingerprints first.
    docker exec "$MAIN" sh -c "rm -rf $FP/gk-* $FP/gatekeep-*"
    $DEV state "$SEQ" "$t" --discard >/tmp/reach-state.log 2>&1 || { tail -20 /tmp/reach-state.log; status=1; continue; }
    docker exec "$MAIN" rm -rf /tmp/reachability && docker cp "$HERE" "$MAIN:/tmp/reachability"
    $DEV sh "$SEQ" -- bash "/tmp/reachability/$t.sh" || status=1
  done
done
exit $status
