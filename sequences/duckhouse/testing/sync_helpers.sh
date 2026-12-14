#!/usr/bin/env bash
# Copy the master grader helpers into every ticket's tests/ (each ticket ships its own copy), the
# platform probe's included, and the generator's manifest (fact_probes/seed_manifest.json, grader-only:
# tests/ is uploaded after the agent's turn) into the platform probe's tests/.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
for d in "$HERE"/../tickets/*/tests "$HERE"/base_probe/tickets/*/tests; do
    [ -d "$d" ] && cp "$HERE/dh_lib.py" "$d/dh_lib.py"
done
cp "$HERE/fact_probes/seed_manifest.json" "$HERE/base_probe/tickets/DHP-1/tests/seed_manifest.json"
