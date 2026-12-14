#!/bin/bash
# Copy the grader helpers and the production generator into every ticket's tests/.
cd "$(dirname "$0")/../.."
for t in tickets/LL-0*/; do
  [ -d "$t/tests" ] || continue
  cp testing/grader/ll_helpers.py "$t/tests/ll_helpers.py"
  cp environment/platform/production/generate.py "$t/tests/ll_production.py"
done
