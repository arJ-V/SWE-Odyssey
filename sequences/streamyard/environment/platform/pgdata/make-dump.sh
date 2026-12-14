#!/bin/sh
# Image build stage: production's Postgres history. A scratch Postgres gets the base's migrations
# (as deploy applies them, recorded in schema_migrations), then sy-prodgen's tables; schema sy is
# dumped for the db image's initdb (30-production.sh).
set -eu
mkdir -p /tmp/pg /out && chown postgres /tmp/pg /out
gosu postgres initdb -D /tmp/pg -U postgres --auth=trust >/dev/null
gosu postgres pg_ctl -D /tmp/pg -o "-c listen_addresses='' -c fsync=off -c max_wal_size=4GB" -w start >/dev/null
p() { gosu postgres psql -X -q -v ON_ERROR_STOP=1 -U postgres -d postgres "$@"; }
p -c "CREATE ROLE builder" -c "CREATE SCHEMA sy AUTHORIZATION builder"
p -c "SET ROLE builder; SET search_path = sy; CREATE TABLE schema_migrations (version text PRIMARY KEY, checksum text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())"
for f in /migrations/*.sql; do
  v=$(basename "$f")
  sum=$(sha256sum "$f" | cut -d' ' -f1)
  { echo "SET ROLE builder; SET search_path = sy;"; cat "$f"; echo ";"
    echo "INSERT INTO schema_migrations (version, checksum, applied_at) VALUES ('$v', '$sum', '2026-09-29 15:00:00+00');"; } | p
done
cd /prod/pg && { echo "SET ROLE builder;"; cat load.sql; } | p
p -At -c "SELECT 'db size ' || pg_size_pretty(pg_database_size('postgres'))"
gosu postgres pg_dump -U postgres -d postgres -n sy -Fc -f /out/30-production.dump
gosu postgres pg_ctl -D /tmp/pg -w stop >/dev/null
ls -la /out
