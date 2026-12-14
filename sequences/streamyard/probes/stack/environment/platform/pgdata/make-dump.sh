#!/bin/sh
# Image build stage: generate the production history in a scratch Postgres and dump schema sy.
set -eu
mkdir -p /tmp/pg /out && chown postgres /tmp/pg /out
gosu postgres initdb -D /tmp/pg -U postgres --auth=trust >/dev/null
gosu postgres pg_ctl -D /tmp/pg -o "-c listen_addresses='' -c fsync=off -c max_wal_size=4GB" -w start >/dev/null
gosu postgres psql -X -q -v ON_ERROR_STOP=1 -v pad=${SY_PAD:-0} -U postgres -d postgres -f /gen.sql
gosu postgres psql -X -At -U postgres -d postgres -c "SELECT 'db size ' || pg_size_pretty(pg_database_size('postgres'))"
gosu postgres pg_dump -U postgres -d postgres -n sy -Fc -f /out/30-production.dump
gosu postgres pg_ctl -D /tmp/pg -w stop >/dev/null
ls -la /out
