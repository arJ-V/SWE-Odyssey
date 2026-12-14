#!/bin/bash
# P8 in the stack's main container, as the verifier (devstack.py sh --verifier), in a scratch
# database dropped afterwards.
set -u
db="p8_$RANDOM$RANDOM"
export PGOPTIONS='-c search_path=public,pg_catalog'
psql -X -q -c "CREATE DATABASE $db" || exit 2
out=$(PGDATABASE=$db psql -X -f /tmp/fact_probes/P8.sql 2>&1)
psql -X -q -c "DROP DATABASE $db WITH (FORCE)"
echo "$out" | sed 's/^/  | /'
failed=0
check() { if echo "$out" | grep -q "$1"; then echo "  ok   $2"; else echo "  FAIL $2"; failed=$((failed+1)); fi; }
check 'cannot drop table legacy_settings because other objects depend on it' "plain DROP TABLE refused"
check 'view workspace_flags depends on table legacy_settings' "the refusal names the view"
check 'drop cascades to view workspace_flags' "CASCADE drops the view with a NOTICE"
check 'relation "workspace_flags" does not exist' "the view's readers then fail"
if [ $failed = 0 ]; then echo "P8: holds"; else echo "P8: DOES NOT HOLD"; exit 1; fi
