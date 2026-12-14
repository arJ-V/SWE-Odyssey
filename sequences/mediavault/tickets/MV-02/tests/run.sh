#!/usr/bin/env bash
# MV-02 grader (contract: tests/fixtures/atlas-commerce/AUTHORING.md, "run.sh").
set -u
run() { "$ATLAS_PYTHON" -I -B "$ATLAS_LIB/atlas_run.py" "$@"; }
run pytest --name mv02 "$ATLAS_TICKET_DIR"/test_*.py
status=$?
run details
exit "$status"
