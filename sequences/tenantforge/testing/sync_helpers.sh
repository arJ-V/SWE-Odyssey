#!/usr/bin/env bash
# Copy the shared grader helpers into every ticket's tests/ directory.
here="$(cd "$(dirname "$0")" && pwd)"
for dir in "$here"/../tickets/TF-*/tests; do
    cp "$here/tfh.py" "$dir/tfh.py"
    [ -f "$here/policy_eval.py" ] && cp "$here/policy_eval.py" "$dir/policy_eval.py"
done
echo synced
