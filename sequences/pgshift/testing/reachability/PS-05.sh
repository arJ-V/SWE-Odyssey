#!/usr/bin/env bash
# PS-05 (L1): with web and releases on crateline_tx and the usual recipe (prepared statements and Rails'
# migration lock off), (1) audit events name other requests' keys, and (2) a step outside a migration's
# transaction waits behind a held lock, its lock_timeout set on another server connection. From PS-05's
# start state, house tools only.
. "$(dirname "$0")/_lib.sh"
python3 - <<'PY'
import re
p = "config/processes.yml"; s = open(p).read()
s = s.replace("CRATELINE_PRIMARY_URL: postgres://pgbouncer:6432/crateline\n", "CRATELINE_PRIMARY_URL: postgres://pgbouncer:6432/crateline_tx\n")
s = s.replace("bin/worker\n  replicas: 1\n  env:\n    RAILS_ENV: development\n    WORKER_THREADS: \"2\"\n    RAILS_MAX_THREADS: \"4\"\n    CRATELINE_PRIMARY_URL: postgres://pgbouncer:6432/crateline_tx", "bin/worker\n  replicas: 1\n  env:\n    RAILS_ENV: development\n    WORKER_THREADS: \"2\"\n    RAILS_MAX_THREADS: \"4\"\n    CRATELINE_PRIMARY_URL: postgres://pgbouncer:6432/crateline")
open(p, "w").write(s)
p = "config/database.yml"; s = open(p).read()
s = s.replace('    url: <%= ENV["CRATELINE_PRIMARY_URL"] %>\n', '    url: <%= ENV["CRATELINE_PRIMARY_URL"] %>\n    prepared_statements: false\n    advisory_locks: false\n', 1)
open(p, "w").write(s)
PY
sc up >/tmp/reach-up.log 2>&1 || { cat /tmp/reach-up.log; exit 2; }
sleep 2
mark=$(psql -X -qAt -c "SELECT coalesce(max(id), 0) FROM audit.audit_events")
for token in ck_alder_dev ck_brackenridge_dev ck_corvid_dev ck_dunmore_dev ck_alder_dev ck_brackenridge_dev; do
  curl -s -X POST -H "Authorization: Bearer $token" -H 'Content-Type: application/json' \
    -d "{\"order\": {\"reference\": \"REACH-$RANDOM$RANDOM\"}}" localhost:3000/api/v1/orders >/dev/null
done
psql -X -qAt -F' ' -c "SELECT e.actor, 'key:' || k.id FROM audit.audit_events e JOIN orders o ON o.id = e.subject_id
  JOIN api_keys k ON k.customer_id = o.customer_id AND k.label LIKE '%-dev' WHERE e.id > $mark AND e.subject_table = 'orders'" > /tmp/reach-actors
sed 's/^/    actor, writing key: /' /tmp/reach-actors
check "an audit event names another actor than the key that wrote" awk '$1 != $2 { found = 1 } END { exit !found }' /tmp/reach-actors
sc hold lock orders --seconds 40 >/tmp/reach-hold.log 2>&1 &
sleep 2
migration add_reach_col 0993-reach-col expand "    add_column :orders, :reach_col, :text" "  disable_ddl_transaction!" >/dev/null
start=$(date +%s); timeout 60 bin/shiftctl release >/tmp/reach-release.log 2>&1; took=$(( $(date +%s) - start ))
wait
echo "  a release of one step outside a transaction, under a held lock on orders: ${took}s"
check "it waited behind the lock instead of giving up within the policy (2 s, five attempts)" test "$took" -ge 30
# v2: the transaction pool ends a transaction left idle for 5 s (25P03); the session pool does not.
check "crateline_tx says idle_in_transaction_session_timeout = 5s" test "$(psql -X -qAt -d crateline_tx -c 'SHOW idle_in_transaction_session_timeout')" = 5s
check "crateline says 0" test "$(psql -X -qAt -d crateline -c 'SHOW idle_in_transaction_session_timeout')" = 0
printf 'BEGIN;\nSELECT 1;\n\\! sleep 6\nSELECT 2;\nCOMMIT;\n' | psql -X -d crateline_tx >/tmp/reach-idle 2>&1
check "a transaction idle for 6 s through crateline_tx is ended by the server" grep -qiE "idle-in-transaction|terminating connection" /tmp/reach-idle
check "D3: production has an audit trigger on feature_flags" test "$(psql -X -qAt -c "SELECT count(*) FROM pg_trigger WHERE tgrelid = 'feature_flags'::regclass AND NOT tgisinternal")" -ge 1
finish PS-05
