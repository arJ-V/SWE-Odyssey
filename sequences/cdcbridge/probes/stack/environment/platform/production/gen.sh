#!/bin/bash
# The cdcbridge probe's production stage (FROM the db image's PG_IMAGE): generate PGDATA with
# slots, take it after a clean shutdown, then restore it in-stage and compare (SEQUENCE.md 2.5).
set -euo pipefail
export PGDATA=/tmp/pgdata
mkdir -p $PGDATA /out && chown postgres $PGDATA /out
pg() { gosu postgres "$@"; }
sql() { pg psql -X -q -v ON_ERROR_STOP=1 -U postgres "$@"; }
pg initdb -D $PGDATA --locale=C --encoding=UTF8 --wal-segsize=1 -U postgres >/dev/null
cat >> $PGDATA/postgresql.conf <<CONF
listen_addresses = '*'
wal_level = logical
max_replication_slots = 16
max_wal_senders = 16
fsync = off
full_page_writes = off
autovacuum = off
CONF
cat > $PGDATA/pg_hba.conf <<HBA
local   all          postgres                 trust
local   all          all                      scram-sha-256
host    replication  cdc_builder  samenet     scram-sha-256
host    all          all          samenet     scram-sha-256
HBA
pg pg_ctl -D $PGDATA -o "-c listen_addresses=''" -w start >/dev/null
sql -d postgres -f /gen/10-schema.sql
sql -d shop -f /gen/20-data.sql
sql -d postgres -f /gen/30-history.sql
# PG16 dirty-slot test (2.5 step 6): slots whose confirmed position moves by streaming feedback
# alone (restart_lsn and catalog_xmin unchanged), then a remedy, then the clean shutdown.
#   fb_none     no remedy
#   fb_same     pg_replication_slot_advance to the position it already has (the design's remedy)
#   fb_restart  the client streams again after a CHECKPOINT (the design's other remedy)
#   fb_forward  pg_replication_slot_advance to the current insert position (moves it forward)
recv() { pg pg_recvlogical -d shop -U postgres -S $1 --start -E "$2" -f /dev/null -s 1 -F 1 2>/dev/null || true; }
: > /out/fb.attempts
for s in fb_none fb_same fb_restart fb_forward; do
  for attempt in 1 2 3 4 5 6 7 8 9 10 11 12; do
    sql -d shop -c "SELECT pg_create_logical_replication_slot('$s', 'test_decoding')" >/dev/null
    before=$(sql -d shop -At -c "SELECT restart_lsn || ' ' || catalog_xmin FROM pg_replication_slots WHERE slot_name = '$s'")
    sql -d shop -c "UPDATE app.order_lines SET qty = qty + 1 WHERE order_id <= 7" >/dev/null
    recv $s "$(sql -d shop -At -c 'SELECT pg_current_wal_lsn()')"
    after=$(sql -d shop -At -c "SELECT restart_lsn || ' ' || catalog_xmin FROM pg_replication_slots WHERE slot_name = '$s'")
    echo "$s attempt $attempt: restart/xmin before [$before] after [$after]" >> /out/fb.attempts
    [ "$before" = "$after" ] && break
    sql -d shop -c "SELECT pg_drop_replication_slot('$s')" >/dev/null
  done
done
sql -d postgres -At -F' ' -c "SELECT slot_name, confirmed_flush_lsn, restart_lsn, catalog_xmin FROM pg_replication_slots WHERE slot_name LIKE 'fb_%' ORDER BY 1" > /out/fb.streamed
sql -d shop -At -c "SELECT pg_replication_slot_advance('fb_same', confirmed_flush_lsn) FROM pg_replication_slots WHERE slot_name = 'fb_same'" > /out/fb.same_result
sql -d postgres -c "CHECKPOINT" >/dev/null
recv fb_restart "$(sql -d shop -At -c 'SELECT pg_current_wal_lsn()')"
sql -d shop -At -c "SELECT pg_replication_slot_advance('fb_forward', pg_current_wal_lsn())" > /out/fb.forward_result
# production_meta: positions and backlog digests, recorded before the shutdown
sql -d postgres <<'SQL'
CREATE SCHEMA platform;
CREATE TABLE platform.production_meta AS
  SELECT slot_name, plugin, confirmed_flush_lsn, restart_lsn, catalog_xmin::text AS catalog_xmin,
         (SELECT system_identifier FROM pg_control_system()) AS system_identifier
  FROM pg_replication_slots;
REVOKE ALL ON SCHEMA platform FROM PUBLIC;
SQL
digest() { sql -d shop -At -c "SELECT md5(coalesce(string_agg(lsn::text || ':' || encode(data, 'hex'), ',' ORDER BY lsn), '')), count(*) FROM pg_logical_slot_peek_binary_changes('$1', NULL, NULL, 'proto_version', '1', 'publication_names', 'cdc_main')"; }
echo "main=$(digest cdcbridge_main) dr=$(digest cdcbridge_dr)" > /out/peek.before
sql -d shop -At -c "SELECT md5(string_agg(data, ',' ORDER BY lsn)) FROM pg_logical_slot_peek_changes('ledger_audit', NULL, NULL)" > /out/audit.before
sql -d postgres -At -F' ' -c "SELECT slot_name, confirmed_flush_lsn, restart_lsn, catalog_xmin FROM pg_replication_slots ORDER BY 1" > /out/slots.before
# logical truth (no LSNs): per-table content digests, for the two-architecture comparison
sql -d shop -At -c "SELECT string_agg(t || '=' || d, E'\n' ORDER BY t) FROM (
  SELECT 'customers' t, md5(string_agg(c::text, ',' ORDER BY id)) d FROM app.customers c UNION ALL
  SELECT 'invoices', md5(string_agg(c::text, ',' ORDER BY id)) FROM app.invoices c UNION ALL
  SELECT 'payments', md5(string_agg(c::text, ',' ORDER BY id)) FROM app.payments c UNION ALL
  SELECT 'contracts', md5(string_agg(c::text, ',' ORDER BY id)) FROM app.contracts c UNION ALL
  SELECT 'order_lines', md5(string_agg(c::text, ',' ORDER BY order_id, line_no)) FROM app.order_lines c UNION ALL
  SELECT 'orders', md5(string_agg(c::text, ',' ORDER BY id)) FROM app.orders c) x" > /out/truth.txt
sql -d postgres -At -c "SELECT 'db_size_shop=' || pg_size_pretty(pg_database_size('shop'))" >> /out/slots.before
pg pg_ctl -D $PGDATA -m fast -w stop >/dev/null
du -sh $PGDATA $PGDATA/pg_wal | tr '\t' ' ' > /out/sizes.txt
tar -C $PGDATA --zstd -cf /out/pgdata.tar.zst .
ls -la /out/pgdata.tar.zst >> /out/sizes.txt
{ echo "server=$(postgres --version)"; echo "arch=$(uname -m)"; echo "glibc=$(ldd --version | sed -n 1p)"; } > /out/production.meta
# in-stage restore check
C=/tmp/check; mkdir -p $C && tar -C $C --zstd -xf /out/pgdata.tar.zst && chown -R postgres $C && chmod 700 $C
pg pg_ctl -D $C -o "-c listen_addresses='' -c port=5433" -w start >/dev/null
sqlc() { pg psql -X -q -p 5433 -v ON_ERROR_STOP=1 -U postgres "$@"; }
sqlc -d postgres -At -F' ' -c "SELECT slot_name, confirmed_flush_lsn, restart_lsn, catalog_xmin FROM pg_replication_slots ORDER BY 1" > /out/slots.after
digestc() { sqlc -d shop -At -c "SELECT md5(coalesce(string_agg(lsn::text || ':' || encode(data, 'hex'), ',' ORDER BY lsn), '')), count(*) FROM pg_logical_slot_peek_binary_changes('$1', NULL, NULL, 'proto_version', '1', 'publication_names', 'cdc_main')"; }
echo "main=$(digestc cdcbridge_main) dr=$(digestc cdcbridge_dr)" > /out/peek.after
sqlc -d shop -At -c "SELECT md5(string_agg(data, ',' ORDER BY lsn)) FROM pg_logical_slot_peek_changes('ledger_audit', NULL, NULL)" > /out/audit.after
pg pg_ctl -D $C -m fast -w stop >/dev/null
echo "== slots before shutdown"; cat /out/slots.before; echo "== slots after restore"; cat /out/slots.after
echo "== peek"; cat /out/peek.before /out/peek.after; cat /out/sizes.txt; echo "== fb streamed"; cat /out/fb.streamed /out/fb.same_result /out/fb.forward_result
# the build fails unless production's slots and backlog come back identical
grep -E '^(cdcbridge_|ledger_audit)' /out/slots.before > /tmp/a; grep -E '^(cdcbridge_|ledger_audit)' /out/slots.after > /tmp/b
cmp /tmp/a /tmp/b && cmp /out/peek.before /out/peek.after && cmp /out/audit.before /out/audit.after
echo "in-stage restore check: production slots and backlog identical"
