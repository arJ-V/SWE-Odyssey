#!/usr/bin/env bash
# Copy the master grader helpers into every ticket's tests/ (each ticket ships its own copy):
# relay_helpers.py; frozen.sha256 (the frozen tools' sha256, from the image's
# /opt/relay-grader/MANIFEST.sha256; the helpers check the tools against it before using them); and
# production.json (the generated production facts graders need, from
# environment/platform/production/facts.json; tests/ reaches the container only after the agent).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
for d in "$HERE"/../tickets/*/tests; do
  cp "$HERE/relay_helpers.py" "$d/relay_helpers.py"
  cp "$HERE/frozen.sha256" "$d/frozen.sha256"
  cp "$HERE/production.json" "$d/production.json"
done
