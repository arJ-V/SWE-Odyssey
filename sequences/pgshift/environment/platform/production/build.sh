#!/bin/sh
# Builds the production snapshot in the image's `production` stage (environment/Dockerfile): a scratch
# Postgres 17.12 with the platform's roles and schemas (initdb/00-roles.sql, 10-database.sql), the base's
# migrations applied by the base's own runner as the builder, production's history (generate.rb, as the
# superuser, triggers off), production's hand-made changes (drift.sql), then the dumps db's initdb
# restores at every start (initdb/30-production.sh):
#   /out/crateline.dump   pg_dump -Fc of schemas public and reporting
#   /out/audit.dump       pg_dump -Fc --data-only of audit.audit_events
#   /out/SHA256SUMS
# Usage: build.sh <app dir> <initdb dir> <out dir>
set -eu
APP=$1
INITDB=$2
OUT=$3
HERE=$(cd "$(dirname "$0")" && pwd)
PGBIN=/usr/lib/postgresql/17/bin
export PGDATA=/tmp/production/data PGHOST=/tmp/production/sock PGPORT=5432
mkdir -p "$PGDATA" "$PGHOST" "$OUT"
chown -R postgres:postgres /tmp/production "$OUT"
as_pg() { runuser -u postgres -- "$@"; }

as_pg "$PGBIN/initdb" -D "$PGDATA" -U postgres --auth=trust -E UTF8 --locale=C.UTF-8 >/dev/null
as_pg "$PGBIN/pg_ctl" -D "$PGDATA" -w -l /tmp/production/server.log \
  -o "-c listen_addresses='' -k $PGHOST -c fsync=off -c synchronous_commit=off -c full_page_writes=off -c max_wal_size=4GB" start >/dev/null
trap 'as_pg "$PGBIN/pg_ctl" -D "$PGDATA" -m fast stop >/dev/null 2>&1 || true' EXIT

as_pg psql -X -q -v ON_ERROR_STOP=1 -U postgres -d postgres -c "CREATE DATABASE crateline"
as_pg psql -X -q -v ON_ERROR_STOP=1 -U postgres -d crateline -f "$INITDB/00-roles.sql" -f "$INITDB/10-database.sql"

# The app's migrations, as the builder (it owns what they create). The schema cache dump is left out:
# the runner and the generator read the database itself.
cp -a "$APP" /tmp/production/app
rm -f /tmp/production/app/db/schema_cache.yml
chown -R postgres:postgres /tmp/production/app
url() { echo "postgres:///crateline?host=$PGHOST&user=$1"; }
cd /tmp/production/app
as_pg env HOME=/tmp/production RAILS_ENV=development CRATELINE_PRIMARY_URL="$(url builder)" CRATELINE_REPLICA_URL="$(url builder)" \
  bin/rails db:migrate >/tmp/production/migrate.log
as_pg env HOME=/tmp/production RAILS_ENV=development CRATELINE_PRIMARY_URL="$(url postgres)" CRATELINE_REPLICA_URL="$(url postgres)" \
  PRODUCTION_ORDERS="${PRODUCTION_ORDERS:-30000}" bin/rails runner "$HERE/generate.rb"
as_pg psql -X -q -v ON_ERROR_STOP=1 -U postgres -d crateline -f "$HERE/drift.sql"
as_pg psql -X -q -U postgres -d crateline -c "VACUUM ANALYZE"

as_pg pg_dump -U postgres -d crateline -Fc -Z 1 -n public -n reporting -f "$OUT/crateline.dump"
as_pg pg_dump -U postgres -d crateline -Fc -Z 1 --data-only -t audit.audit_events -f "$OUT/audit.dump"
cd "$OUT" && sha256sum crateline.dump audit.dump > SHA256SUMS
as_pg psql -X -qAt -U postgres -d crateline -c "SELECT 'snapshot: ' || pg_size_pretty(pg_database_size('crateline'))"
ls -l "$OUT"
