#!/bin/sh
# Builds workdock's production snapshot inside the image build (Dockerfile, stage `production`):
# docs/design/workdock/HARDENING-V2.md, section 3.1. Nothing it makes is committed.
#
#   /production/build.sh   ->  /out/30-production.pgdump (pg_dump custom format, the whole database)
#
# A scratch Postgres (the db service's own image) gets initdb/00-roles.sql and 10-database.sql, the
# base's migrations as the builder with the base runner's bookkeeping (schema_migrations: name and
# sha256 of each file, as `dockctl db migrate` records them), the reference data, then the world of
# world.py: the directory's people, the application's rows, and what other teams made by hand.
set -eu
P=/production
export PGDATA=/tmp/pgdata PGHOST=/tmp PGUSER=postgres
# Runs as postgres (the Dockerfile's USER); /out is its.
mkdir -p "$PGDATA" /tmp/world
initdb -D "$PGDATA" --auth=trust --username=postgres --encoding=UTF8 --locale=C.UTF-8 >/dev/null
pg_ctl -D "$PGDATA" -w -s -o "-c fsync=off -c listen_addresses='' -c unix_socket_directories=/tmp -c max_wal_size=4GB" start

q() { psql -X -q -v ON_ERROR_STOP=1 "$@"; }
q -d postgres -c "CREATE DATABASE workdock"
q -d workdock -f "$P/initdb/00-roles.sql"
q -d workdock -f "$P/initdb/10-database.sql"

python3 "$P/world.py" /tmp/world
q -d workdock -1 -f /tmp/world/directory.sql

q -U builder -d workdock -c "CREATE TABLE IF NOT EXISTS schema_migrations (
    name text PRIMARY KEY, checksum text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())"
n=0
for file in "$P"/migrations/*.sql; do
    name=$(basename "$file")
    sum=$(sha256sum "$file" | cut -d' ' -f1)
    n=$((n + 1))
    # Applied over production's first months, in order.
    q -U builder -d workdock -1 -f "$file" \
      -c "INSERT INTO schema_migrations (name, checksum, applied_at) VALUES ('$name', '$sum', timestamptz '2025-03-01T07:00:00Z' + $n * interval '9 days')"
done
q -U builder -d workdock -1 -f "$P/seed/reference.sql"
q -U builder -d workdock -1 -f /tmp/world/data.sql
q -d workdock -1 -f /tmp/world/objects.sql
q -d workdock -c "VACUUM (ANALYZE)"
pg_dump -Fc -Z 6 -d workdock -f /out/30-production.pgdump
q -d workdock -At -c "SELECT 'production: ' || pg_size_pretty(pg_database_size('workdock'))"
ls -l /out/30-production.pgdump
pg_ctl -D "$PGDATA" -w -s stop
rm -rf "$PGDATA" /tmp/world
