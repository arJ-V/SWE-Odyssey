#!/usr/bin/env bash
# Copy the master grader helper into every ticket's tests/ (each ticket ships its own copy), the
# platform probe's included.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
for d in "$HERE"/../tickets/*/tests "$HERE"/base_probe/tickets/*/tests; do
    [ -d "$d" ] && cp "$HERE/gk_lib.py" "$d/gk_lib.py"
done
exit 0
