#!/bin/sh
# Image build stage: generate the production history in a scratch Postgres, dump it (-Fc).
set -eu
mkdir -p /tmp/pg /out && chown postgres /tmp/pg /out
gosu postgres initdb -D /tmp/pg -U postgres --auth=trust >/dev/null 2>&1 || su-exec postgres initdb -D /tmp/pg -U postgres --auth=trust >/dev/null
gosu postgres pg_ctl -D /tmp/pg -o "-c listen_addresses='' -c fsync=off" -w start >/dev/null
gosu postgres psql -X -q -v ON_ERROR_STOP=1 -U postgres -d postgres -f /gen.sql
gosu postgres psql -X -At -U postgres -d postgres -c "SELECT 'db size ' || pg_size_pretty(pg_database_size('postgres'))" | tee /out/size.txt
gosu postgres pg_dumpall -U postgres --globals-only > /out/globals.sql
gosu postgres pg_dump -U postgres -d postgres -n sched -n platform -Fc -f /out/30-production.dump
gosu postgres pg_ctl -D /tmp/pg -w stop >/dev/null
ls -la /out/30-production.dump | tee -a /out/size.txt
