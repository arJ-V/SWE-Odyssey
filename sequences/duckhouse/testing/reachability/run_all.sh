#!/usr/bin/env bash
# Run duckhouse's L1 reachability probes (docs/design/HARDENING.md, L1 guard), each in its ticket's start
# state, the way the agent works: on the dev stack (scripts/atlas/devstack.py), `state` for the ticket
# (reset, the start tree, the standard deploy), then the probe copied into the workstation and run in /app
# with the agent's toolchain, timed. From the repository root, with the stack up
# (scripts/atlas/devstack.py up sequences/duckhouse):
#
#   bash sequences/duckhouse/testing/reachability/run_all.sh [DH-02 DH-03 ...]
set -uo pipefail
SEQ=sequences/duckhouse
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
tickets="${*:-DH-02 DH-03 DH-04 DH-05 DH-06 DH-07 DH-08}"
status=0
for t in $tickets; do
    uv run --python 3.12 python scripts/atlas/devstack.py state "$SEQ" "$t" --discard > /dev/null || { echo "== $t: state failed"; status=1; continue; }
    main="$(docker ps -q --filter label=com.docker.compose.service=main --filter name=atlasdev-duckhouse | head -1)"
    for probe in "$HERE"/"$t"_*.py; do
        echo "== $t ($(basename "$probe"))"
        docker exec "$main" mkdir -p /tmp/reachability
        docker cp "$HERE/_probe.py" "$main:/tmp/reachability/_probe.py" > /dev/null
        docker cp "$probe" "$main:/tmp/reachability/" > /dev/null
        docker exec "$main" chmod -R a+rX /tmp/reachability
        started=$(date +%s)
        uv run --python 3.12 python scripts/atlas/devstack.py sh "$SEQ" -- \
            /opt/dh-venv/bin/python -B "/tmp/reachability/$(basename "$probe")" || status=1
        elapsed=$(( $(date +%s) - started ))
        echo "   wall: ${elapsed}s (limit 300s)"
        [ "$elapsed" -le 300 ] || status=1
        docker exec "$main" rm -rf /tmp/reachability
    done
done
exit $status
