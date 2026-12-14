#!/bin/bash
# cdcbridge P7 (PgJDBC half), P8 (stream start), P17, P21 (active slot), P9, P10, P14 (bridge start).
# Run in main as root with the builder identity in the environment.
set -u
J() { java -cp "/opt/cdc-probe/lib/*" /opt/cdc-probe/CdcProbe.java "$@"; }
pos() { psql -X -At -c "SELECT confirmed_flush_lsn || ' ' || restart_lsn FROM pg_replication_slots WHERE slot_name = '$1'"; }
echo "== P21 active rehearsal slot"
psql -X -q -c "CREATE DATABASE shop_rh_act TEMPLATE shop_template STRATEGY FILE_COPY"
psql -X -q -d shop_rh_act -c "SELECT pg_create_logical_replication_slot('rh_act', 'pgoutput')" >/dev/null
pg_recvlogical -d shop_rh_act -S rh_act --start -o proto_version=1 -o publication_names=cdc_main -f /dev/null 2>/dev/null & rp=$!
sleep 2
echo "p21_drop_while_active: $(psql -X -c 'DROP DATABASE shop_rh_act' 2>&1 | tr '\n' ' ')"
kill $rp; wait $rp 2>/dev/null; sleep 1
echo "p21_drop_after_client_stopped: $(psql -X -c 'DROP DATABASE shop_rh_act' 2>&1 | tr '\n' ' ') slot_left=$(psql -X -At -c "SELECT count(*) FROM pg_replication_slots WHERE slot_name = 'rh_act'")"
echo "== P7c/P17 stream cdcbridge_dr for 4 s, never setFlushedLSN"
echo "p7_dr_before: $(pos cdcbridge_dr)"
J stream cdcbridge_dr 4
echo "p7_dr_after: $(pos cdcbridge_dr)"
echo "== P8 stream cdcbridge_main from its restart_lsn (before confirmed)"
read conf rst <<<"$(pos cdcbridge_main)"
echo "p8_main_confirmed=$conf requested_start=$rst"
J stream cdcbridge_main 3 "$rst"
echo "p8_main_after: $(pos cdcbridge_main)"
echo "p8_first_pending_lsn: $(psql -X -At -c "SELECT min(lsn) FROM pg_logical_slot_peek_binary_changes('cdcbridge_main', NULL, NULL, 'proto_version', '1', 'publication_names', 'cdc_main')")"
echo "== P9 DuckDB: one writer per file"
D=/tmp/duck; rm -rf $D; mkdir -p $D
J duck-hold $D/wh.duckdb rw 12 & hp=$!; sleep 6
J duck-open $D/wh.duckdb rw
J duck-open $D/wh.duckdb ro
/opt/atlas-grader/bin/python3 -c "
import duckdb
try:
    duckdb.connect('$D/wh.duckdb', read_only=True); print('python ro open ok')
except Exception as e: print('python ro open FAILED:', str(e).splitlines()[0][:150])"
wait $hp
echo "== P10 DuckDB native library as nobody with its own tmpdir"
H=/tmp/nobodyrun; rm -rf $H; mkdir -p $H/tmp; chown -R nobody $H
runuser -u nobody -- env -i PATH=/opt/java/openjdk/bin:/usr/bin:/bin JAVA_HOME=/opt/java/openjdk HOME=$H \
  java -Djava.io.tmpdir=$H/tmp -cp "/opt/cdc-probe/lib/*" /opt/cdc-probe/CdcProbe.java duck-open $H/x.duckdb rw
ls $H/tmp | head -3
echo "== P14 bridge-style start (JVM, connect, stream), 5 runs"
for i in 1 2 3 4 5; do s=$(date +%s%N); J stream cdcbridge_main 0 >/dev/null 2>&1; echo "p14_stream_start_run$i=$(( ($(date +%s%N)-s)/1000000 ))ms (source launcher, includes compile)"; done
mkdir -p /tmp/cp && javac -cp "/opt/cdc-probe/lib/*" -d /tmp/cp /opt/cdc-probe/CdcProbe.java
for i in 1 2 3; do s=$(date +%s%N); java -cp "/tmp/cp:/opt/cdc-probe/lib/*" CdcProbe stream cdcbridge_main 0 >/dev/null 2>&1; echo "p14_stream_start_compiled_run$i=$(( ($(date +%s%N)-s)/1000000 ))ms"; done
