#!/bin/sh
# LocalStack ready hook: restore ledgerline's production world (platform/production/restore.py).
# A shell hook runs as its own process; a non-zero exit marks the hook FAILED in /_localstack/init.
exec /opt/code/localstack/.venv/bin/python -B /opt/ledgerline-production/restore.py
