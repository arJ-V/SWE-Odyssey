#!/usr/bin/env bash
# Run the L1 reachability probes, each in its ticket's start state, the way the agent works: on the
# dev stack (scripts/atlas/devstack.py), `state` for the ticket (reset, the start tree, the standard
# deploy), then the probe copied into the workstation and run there, in /app, timed. From the repository
# root, with the stack up (scripts/atlas/devstack.py up sequences/featurely):
#
#   bash sequences/featurely/testing/reachability/run_all.sh [FT-02 FT-03 FT-04 FT-08]
set -uo pipefail
SEQ=sequences/featurely
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
tickets="${*:-FT-02 FT-03 FT-04 FT-05 FT-06 FT-07 FT-08}"
status=0
for t in $tickets; do
  uv run --python 3.12 python scripts/atlas/devstack.py state "$SEQ" "$t" --discard > /dev/null || { status=1; continue; }
  for probe in "$HERE"/"$t"_*.py; do
    echo "== $t ($(basename "$probe"))"
    main="$(docker ps -q --filter label=com.docker.compose.service=main --filter name=atlasdev-featurely | head -1)"
    docker exec "$main" mkdir -p /tmp/reachability
    docker cp "$HERE/_probe.py" "$main:/tmp/reachability/_probe.py" > /dev/null
    docker cp "$probe" "$main:/tmp/reachability/" > /dev/null
    docker exec "$main" chmod -R a+rX /tmp/reachability
    started=$(date +%s)
    uv run --python 3.12 python scripts/atlas/devstack.py sh "$SEQ" -- \
        /opt/featurely-venv/bin/python "/tmp/reachability/$(basename "$probe")" || status=1
    elapsed=$(( $(date +%s) - started ))
    echo "   wall: ${elapsed}s (limit 300s)"
    [ "$elapsed" -le 300 ] || status=1
    docker exec "$main" rm -rf /tmp/reachability
  done
done
exit $status
