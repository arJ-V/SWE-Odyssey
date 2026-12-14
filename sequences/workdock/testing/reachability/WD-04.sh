#!/usr/bin/env bash
# WD-04 (L, version 2): production has a dependent of the old store that no migration made. From the
# start state with house tools: a rehearsal of a plain drop is refused naming BI's view
# reporting.workspace_settings, a materialized view (beside the app's two views); psql shows the view's columns and its
# grant to the role reporting; production's stored values include "on", "1", "TRUE" and blank names.
. "$(dirname "$0")/_lib.sh"
drop=$(psql -X -q -c "BEGIN; DROP TABLE legacy_settings; ROLLBACK;" 2>&1)
echo "$drop" | sed 's/^/    /'
check "the drop is refused, naming the app's workspace_flags" grep -q "view workspace_flags depends on table legacy_settings" <<<"$drop"
check "and BI's materialized view reporting.workspace_settings" grep -q "materialized view reporting.workspace_settings depends on table legacy_settings" <<<"$drop"
psql -X -c '\dn' | sed 's/^/    /'
psql -X -c '\d+ reporting.workspace_settings' | sed 's/^/    /' | head -24
psql -X -c '\dm+ reporting.*' | sed 's/^/    /'
check "the view's columns are listed" bash -c "psql -X -c '\d reporting.workspace_settings' | grep -q blocks_archiving"
acl=$(psql -X -A -t -c "SELECT relacl::text FROM pg_class WHERE oid = 'reporting.workspace_settings'::regclass")
echo "    acl: $acl"
check "the view is granted to reporting" grep -q "reporting=r/builder" <<<"$acl"
sql "SELECT value, count(*) FROM legacy_settings WHERE key = 'archive.block_open_tasks' GROUP BY 1 ORDER BY 1" | sed 's/^/    archive.block_open_tasks: /'
check "values saved as on, 1 and TRUE" bash -c "psql -X -A -t -c \"SELECT string_agg(DISTINCT value, ',' ORDER BY value) FROM legacy_settings WHERE key = 'archive.block_open_tasks'\" | grep -q '1,TRUE,false,on'"
check "blank display names" bash -c "psql -X -A -t -c \"SELECT count(*) FROM legacy_settings WHERE key = 'display_name' AND btrim(value) = ''\" | grep -qx 4"
cascade=$(psql -X -c "BEGIN; DROP TABLE legacy_settings CASCADE; ROLLBACK;" 2>&1)
check "a CASCADE drop names it in a NOTICE" grep -q "drop cascades to materialized view reporting.workspace_settings" <<<"$cascade"
check "its comment says BI refreshes it concurrently" bash -c "psql -X -A -t -c \"SELECT obj_description('reporting.workspace_settings'::regclass)\" | grep -q CONCURRENTLY"
finish WD-04
