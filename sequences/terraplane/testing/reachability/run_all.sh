#!/usr/bin/env bash
# Run the L1 reachability probes, each in its ticket's start state, the way the agent works: on the dev stack
# (scripts/atlas/devstack.py), `state` for the ticket (reset, the start tree, the standard deploy), then the
# probe copied into the workstation and run there, in /app, as the builder, timed. From the repository root,
# with the stack up (scripts/atlas/devstack.py [--work W] up sequences/terraplane):
#
#   bash sequences/terraplane/testing/reachability/run_all.sh [TP-02 TP-04 ...]
set -uo pipefail
SEQ=sequences/terraplane
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DS=(uv run --python 3.12 python scripts/atlas/devstack.py ${DEVSTACK_ARGS:-})
tickets="${*:-TP-02 TP-04 TP-05 TP-06 TP-07 TP-08}"
status=0
for t in $tickets; do
    "${DS[@]}" state "$SEQ" "$t" --discard > /dev/null || { echo "== $t: state failed"; status=1; continue; }
    # `state` also runs the post-setup hook ([platform].post_setup): the account's production world is replayed.
    main="$(docker ps -q --filter "name=^${DEVSTACK_NAME:-atlasdev-terraplane}-ws$" | head -1)"
    [ -n "$main" ] || { echo "== $t: no workstation container"; status=1; continue; }
    docker exec "$main" mkdir -p /tmp/reachability
    for probe in "$HERE"/"$t"_*.py; do
        docker cp "$HERE/_probe.py" "$main:/tmp/reachability/_probe.py" > /dev/null
        docker cp "$probe" "$main:/tmp/reachability/" > /dev/null
        docker exec "$main" chmod -R a+rX /tmp/reachability
        echo "== $t ($(basename "$probe"))"
        started=$(date +%s)
        "${DS[@]}" sh "$SEQ" -- python3 "/tmp/reachability/$(basename "$probe")" || status=1
        elapsed=$(( $(date +%s) - started ))
        echo "   wall: ${elapsed}s (limit 300s)"
        [ "$elapsed" -le 300 ] || status=1
    done
    docker exec "$main" rm -rf /tmp/reachability
done
exit $status
