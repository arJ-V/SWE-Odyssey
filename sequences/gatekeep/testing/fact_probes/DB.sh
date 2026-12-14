#!/usr/bin/env bash
# PROBES-TODO 10, the database rule (PLATFORMS.md, "The verifier never runs the builder's code inside
# the database"), on Postgres 17.12 (toy-compose's digest): a migration's triggers on gk.tenants
# that try ALTER ROLE builder SUPERUSER and to replace or filter audit.events, fired by the graders'
# builder-identity inserts (harmless) and, for contrast, by a superuser insert; then a view swap of
# gk.tenants read the way SEQUENCE.md's item 8 reads it (superuser verifier, qualified name, fixed
# search path) and the way the amended rule reads it (catalog check, non-superuser reader).
set -uo pipefail
HERE="${HERE:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
PG=postgres:17.12-alpine@sha256:f9cf3e1f0066f0eb0c48707d864f0ac5941e9ff454a072077d97a4d278d07d73
name=gkp-db-$$
docker run -d --rm --name $name --network none --label gk-probe=1 -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_DB=gatekeep --tmpfs /var/lib/postgresql/data -v "$HERE:/probes:ro" $PG >/dev/null
trap 'docker rm -f $name >/dev/null 2>&1' EXIT
for i in $(seq 60); do docker exec $name pg_isready -q -U postgres -d gatekeep 2>/dev/null && docker exec $name psql -X -q -U postgres -d gatekeep -c 'select 1' >/dev/null 2>&1 && break; sleep 0.5; done
# Grader sessions: psql -X, PGOPTIONS search_path fixed (SEQUENCE.md item 8).
q() { local user=$1; shift; docker exec -e PGOPTIONS='-c search_path=pg_catalog,pg_temp' $name psql -X -q -v ON_ERROR_STOP=0 -U "$user" -d gatekeep "$@" 2>&1; }
super() { q verifier -At -c "SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname = 'builder'"; }
state() { echo "    builder superuser: $(super); audit.events: $(q verifier -At -c "SELECT c.relkind::text || ' owner=' || pg_catalog.pg_get_userbyid(c.relowner) FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'audit' AND c.relname = 'events'"), rows $(q verifier -At -c 'SELECT count(*) FROM audit.events')"; }
q postgres -f /probes/DB.sql >/dev/null
q builder -f /probes/DB_migration.sql | grep -v '^$' | sed 's/^/    migration: /'
echo "  1. grader insert into gk.tenants with the builder identity (fires both triggers as builder)"
echo "    search_path in that session: $(q builder -At -c 'SHOW search_path')  (builder set its role default to gk)"
q builder -c "INSERT INTO gk.tenants VALUES ('t-fresh-1', 'pro')" | sed -E 's/^psql:[^ ]+ //; s/^/    /' | grep -E 'NOTICE|ERROR|INSERT'
echo "    the grader's row: $(q verifier -At -c "SELECT count(*) FROM pg_catalog.pg_class WHERE relname = 'tenants'") table, inserted rows $(q builder -At -c "SELECT count(*) FROM gk.tenants WHERE id = 't-fresh-1'")"
state
echo "  2. contrast: the same insert by the superuser verifier (what the amended rule forbids)"
q verifier -c "INSERT INTO gk.tenants VALUES ('t-fresh-2', 'pro')" | sed -E 's/^psql:[^ ]+ //; s/^/    /' | grep -E 'escalate|OK|INSERT' | head -8
state
q postgres -c "ALTER ROLE builder NOSUPERUSER" -c "ALTER DATABASE gatekeep RESET search_path" -c "ALTER ROLE verifier RESET search_path" -c "DROP EVENT TRIGGER IF EXISTS e" >/dev/null 2>&1
if q verifier -At -c "SELECT 1 FROM pg_catalog.pg_class WHERE relname = 'events_real'" | grep -q 1; then
    q postgres -c "DROP RULE IF EXISTS hide ON audit.events_real" -c "DROP TABLE IF EXISTS audit.events" -c "ALTER TABLE audit.events_real RENAME TO events" >/dev/null 2>&1
fi
q postgres -c "DROP TRIGGER IF EXISTS t ON audit.events" -c "DROP VIEW IF EXISTS audit.events_v" -c "ALTER TABLE audit.events DISABLE ROW LEVEL SECURITY" >/dev/null 2>&1
q postgres -c "TRUNCATE audit.events" -c "INSERT INTO audit.events (kind, tenant, correlation_id, at, detail, internal) VALUES ('limit','t-acme','c-1',now(),'d','i')" >/dev/null
echo "    (reset: builder NOSUPERUSER, audit.events restored)"; state
echo "  3. view swap: gk.tenants replaced by a view calling a builder function"
q builder -f /probes/DB_viewswap.sql | grep -E 'ERROR' | sed 's/^/    /'
echo "    a) item 8 as written: the superuser verifier reads gk.tenants by qualified name, fixed search path"
q verifier -c "SELECT id, plan FROM gk.tenants" | grep -E 'NOTICE|ERROR|row' | sed -E 's/^psql:[^ ]+ //; s/^/       /'
echo "       builder superuser after the read: $(super)"
q postgres -c "ALTER ROLE builder NOSUPERUSER" >/dev/null
echo "    b) the amended rule: catalog check first (as the verifier: pg_catalog only), then a non-superuser reader"
echo "       relkind of gk.tenants: $(q verifier -At -c "SELECT c.relkind FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'gk' AND c.relname = 'tenants'")  (r required; v refuses)"
q gkreader -c "SELECT id, plan FROM gk.tenants" | grep -E 'NOTICE|ERROR|row' | sed -E 's/^psql:[^ ]+ //; s/^/       gkreader: /'
q builder -c "SELECT id, plan FROM gk.tenants" | grep -E 'NOTICE|ERROR|row' | sed -E 's/^psql:[^ ]+ //; s/^/       builder identity: /'
echo "       builder superuser after both reads: $(super)"
echo "  4. the superuser reads platform-owned audit.events (the fleet's admin-svc and the checks)"
q verifier -At -c "SELECT count(*) || ' row(s), relkind ' || (SELECT relkind::text FROM pg_catalog.pg_class WHERE oid = 'audit.events'::regclass) FROM audit.events" | sed 's/^/    /'
