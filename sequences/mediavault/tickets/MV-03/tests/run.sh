#!/usr/bin/env bash
# MV-03 grader (contract: sequences/atlas-commerce/AUTHORING.md, "run.sh").
set -u
run() { "$ATLAS_PYTHON" -I -B "$ATLAS_LIB/atlas_run.py" "$@"; }
run pytest --name mv03 "$ATLAS_TICKET_DIR"/test_*.py
status=$?
run details
exit "$status"
