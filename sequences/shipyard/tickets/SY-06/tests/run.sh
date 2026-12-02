#!/usr/bin/env bash
# SY-06 grader (contract: archive/pilot/atlas-commerce/AUTHORING.md, "run.sh").
set -u
run() { "$ATLAS_PYTHON" -I -B "$ATLAS_LIB/atlas_run.py" "$@"; }
run pytest --name sy06 "$ATLAS_TICKET_DIR"/test_*.py
status=$?
run details
exit "$status"
