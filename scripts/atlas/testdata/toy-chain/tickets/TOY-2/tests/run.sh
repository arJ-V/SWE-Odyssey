#!/usr/bin/env bash
set -u
"$ATLAS_PYTHON" -I -B "$ATLAS_LIB/atlas_run.py" pytest --name toy "$ATLAS_TICKET_DIR"/test_*.py
status=$?
"$ATLAS_PYTHON" -I -B "$ATLAS_LIB/atlas_run.py" details
exit "$status"
