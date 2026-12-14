#!/usr/bin/env bash
# Copy the master grader helpers (wd_lib.py) into every ticket's tests/ and the platform probe's
# (each ships its own copy).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
for d in "$HERE"/base_probe/tickets/*/tests "$HERE"/../tickets/*/tests; do
  if [ -d "$d" ]; then cp "$HERE/wd_lib.py" "$d/wd_lib.py"; fi
done
