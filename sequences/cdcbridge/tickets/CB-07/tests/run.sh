#!/usr/bin/env bash
set -u
run() { "$ATLAS_PYTHON" -I -B "$ATLAS_LIB/atlas_run.py" "$@"; }
run pytest --name "$(basename "$(ls "$ATLAS_TICKET_DIR"/test_*.py | head -1)" .py)" "$ATLAS_TICKET_DIR"/test_*.py
status=$?
run details
exit "$status"
