#!/usr/bin/env bash
# Copy the master grader helpers into every ticket's tests/: nl_lib.py, the frozen lm-gate
# (environment/gate/lm_gate) and production_facts.json (environment/platform/production/facts.json).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SEQ="$(dirname "$HERE")"
for d in "$SEQ"/tickets/*/tests; do
  [ -d "$d" ] || continue
  cp "$HERE/nl_lib.py" "$d/nl_lib.py"
  cp "$SEQ/environment/platform/production/facts.json" "$d/production_facts.json"
  rm -rf "$d/lm_gate"
  mkdir -p "$d/lm_gate"
  cp "$SEQ"/environment/gate/lm_gate/*.py "$d/lm_gate/"
done
