#!/usr/bin/env bash
# Copy the master grader helpers into every ticket's tests/ (each ticket ships its own copy):
# sy_helpers.py; frozen.sha256 (the frozen tools' sha256, the image's /opt/sy-grader/MANIFEST.sha256);
# and the production facts graders need (production/: what sy-prodgen wrote beside production,
# never copied into an image; tests/ reaches the container only after the agent's turn).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
for d in "$HERE"/../tickets/*/tests; do
  cp "$HERE/sy_helpers.py" "$HERE/frozen.sha256" "$d/"
  cp "$HERE"/production/* "$d/"
done
