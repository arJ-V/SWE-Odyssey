#!/usr/bin/env bash
# Run cdcbridge's L-fact reachability probes, each in its ticket's start state, as the agent works: on
# the dev stack (scripts/atlas/devstack.py), `state` for the ticket, then the probe copied into main
# and run in /app with the agent's tools, timed. From the repository root, with the stack up:
#
#   STACK=<name> bash sequences/cdcbridge/testing/reachability/run_all.sh [CB-05 CB-06 ...]
set -uo pipefail
SEQ=sequences/cdcbridge
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STACK="${STACK:-atlasdev-cdcbridge}"
ds() { uv run --python 3.12 python scripts/atlas/devstack.py --name "$STACK" "$@"; }
tickets="${*:-CB-02 CB-04 CB-05 CB-06 CB-07 CB-08}"
status=0
for t in $tickets; do
    ds state "$SEQ" "$t" --discard > /dev/null || { echo "== $t: state failed"; status=1; continue; }
    main="$(docker ps -q --filter label=com.docker.compose.service=main --filter "name=$STACK" | head -1)"
    echo "== $t"
    docker exec "$main" mkdir -p /tmp/reachability
    docker cp "$HERE/_probe.py" "$main:/tmp/reachability/_probe.py" > /dev/null
    docker cp "$HERE/$t.py" "$main:/tmp/reachability/" > /dev/null
    docker exec "$main" chmod -R a+rX /tmp/reachability
    started=$(date +%s)
    ds sh "$SEQ" python3 -B "/tmp/reachability/$t.py" || status=1
    elapsed=$(( $(date +%s) - started ))
    echo "   wall: ${elapsed}s (limit 300s)"
    [ "$elapsed" -le 300 ] || status=1
    docker exec "$main" rm -rf /tmp/reachability
done
exit $status
