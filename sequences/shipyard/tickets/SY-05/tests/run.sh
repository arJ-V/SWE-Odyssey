#!/usr/bin/env bash
# SY-05 grader (contract: archive/pilot/atlas-commerce/AUTHORING.md, "run.sh").
set -u
run() { "$ATLAS_PYTHON" -I -B "$ATLAS_LIB/atlas_run.py" "$@"; }
run pytest --name sy05 "$ATLAS_TICKET_DIR"/test_*.py
status=$?
run details
exit "$status"
