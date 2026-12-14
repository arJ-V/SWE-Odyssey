#!/bin/bash
# govdata probe production stage (FROM the db image's PG_IMAGE): generate PGDATA, record the
# catalog and data digests, clean shutdown, tarball, in-stage restore check (SEQUENCE.md 2.5).
set -euo pipefail
export PGDATA=/tmp/pgdata
mkdir -p $PGDATA /out && chown postgres $PGDATA /out
pg() { gosu postgres "$@"; }
sql() { pg psql -X -q -v ON_ERROR_STOP=1 -U postgres "$@"; }
up() { awk '{printf "%d", $1 * 1000}' /proc/uptime; }
t0=$(up)
pg initdb -D $PGDATA --locale=C --encoding=UTF8 -U postgres >/dev/null
cat >> $PGDATA/postgresql.conf <<CONF
listen_addresses = '*'
shared_buffers = 256MB
fsync = off
full_page_writes = off
autovacuum = off
checkpoint_timeout = 1h
max_wal_size = 256MB
min_wal_size = 32MB
CONF
cat > $PGDATA/pg_hba.conf <<HBA
local   all  postgres          trust
local   all  all               scram-sha-256
host    all  all      samenet  scram-sha-256
HBA
pg pg_ctl -D $PGDATA -o "-c listen_addresses=''" -w start >/dev/null
for f in 10-roles 20-wh 30-data 40-dba; do sql -d postgres -v ev_rows=${GD_EV_ROWS:-2100000} -v ql_rows=${GD_QL_ROWS:-1900000} -f /gen/$f.sql; done
cp /gen/digest.sql /tmp/digest.sql
sql -d wh -At -f /tmp/digest.sql > /out/digest.before
echo "generate_ms=$(( $(up) - t0 ))" > /out/sizes.txt
sql -d postgres -c "CHECKPOINT" >/dev/null
sql -d postgres -c "ALTER SYSTEM SET max_wal_size = '64MB'" -c "ALTER SYSTEM SET min_wal_size = '32MB'" -c "SELECT pg_reload_conf()" >/dev/null
sql -d postgres -c "SELECT pg_switch_wal()" -c "CHECKPOINT" -c "CHECKPOINT" >/dev/null
sql -d postgres -At -c "SELECT 'db ' || datname || ' ' || pg_size_pretty(pg_database_size(datname)) FROM pg_database ORDER BY 1" >> /out/sizes.txt
sql -d wh -At -c "SELECT 'table ' || relid::regclass || ' ' || pg_size_pretty(pg_total_relation_size(relid)) FROM pg_statio_user_tables ORDER BY pg_total_relation_size(relid) DESC LIMIT 8" >> /out/sizes.txt
echo "pg_wal $(du -sh $PGDATA/pg_wal | cut -f1)" >> /out/sizes.txt
pg pg_ctl -D $PGDATA -m fast -w stop >/dev/null
du -sh $PGDATA | tr '\t' ' ' >> /out/sizes.txt
tar -C $PGDATA --zstd -cf /out/pgdata.tar.zst .
ls -la /out/pgdata.tar.zst >> /out/sizes.txt
{ echo "server=$(postgres --version)"; echo "arch=$(uname -m)"; echo "glibc=$(ldd --version | sed -n 1p)"; } > /out/production.meta
C=/tmp/check; mkdir -p $C && tar -C $C --zstd -xf /out/pgdata.tar.zst && chown -R postgres $C && chmod 700 $C
pg pg_ctl -D $C -o "-c listen_addresses='' -c port=5433" -w start >/dev/null
pg psql -X -q -p 5433 -U postgres -d wh -At -f /tmp/digest.sql > /out/digest.after
pg pg_ctl -D $C -m fast -w stop >/dev/null
cat /out/sizes.txt /out/digest.before
cmp /out/digest.before /out/digest.after && echo "in-stage restore check: catalog and data digests identical"
