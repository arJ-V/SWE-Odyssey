#!/usr/bin/env bash
# Copy the master grader helpers (ps_lib.py, frozen.json) into every ticket's tests/ (each ticket ships
# its own copy), the platform probe's included.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
for d in "$HERE"/../tickets/*/tests "$HERE"/base_probe/tickets/*/tests; do
    [ -d "$d" ] && cp "$HERE/ps_lib.py" "$HERE/frozen.json" "$d/"
done
