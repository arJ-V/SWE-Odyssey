#!/bin/sh
# At every db start (tmpfs, so every restart): roles, then production into a template, then the
# live database from it by FILE_COPY (SEQUENCE.md "How production is seeded").
set -eu
up() { awk '{printf "%d", $1 * 1000}' /proc/uptime; }
t0=$(up)
psql -X -q -v ON_ERROR_STOP=1 -U postgres -d postgres <<SQL
CREATE ROLE builder LOGIN CREATEDB;
CREATE ROLE sg_reader LOGIN IN ROLE pg_read_all_data;
CREATE ROLE verifier LOGIN SUPERUSER;
CREATE DATABASE schedgrid_production OWNER builder;
SQL
pg_restore -j 4 -U postgres -d schedgrid_production /opt/sg-production/30-production.dump
t1=$(up)
psql -X -q -v ON_ERROR_STOP=1 -U postgres -d postgres <<SQL
ALTER DATABASE schedgrid_production WITH IS_TEMPLATE true ALLOW_CONNECTIONS false;
CREATE DATABASE schedgrid TEMPLATE schedgrid_production STRATEGY FILE_COPY OWNER builder;
SQL
t2=$(up)
echo "pg_restore_ms=$((t1 - t0)) template_copy_ms=$((t2 - t1))" | tee /var/lib/postgresql/data/sg-restore.timing >&2
