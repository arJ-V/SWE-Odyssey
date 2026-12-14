#!/bin/sh
# Restore production into a template and create the live database from it (SEQUENCE.md 2.3).
set -eu
up() { awk '{printf "%d", $1 * 1000}' /proc/uptime; }
t0=$(up)
ms() { echo $(( $(up) - t0 )); }
psql -X -q -v ON_ERROR_STOP=1 -U postgres -d postgres -c "CREATE DATABASE streamyard_production OWNER builder"
pg_restore -j 4 -U postgres -d streamyard_production --no-owner --role=builder /opt/sy-production/30-production.dump
t_restore=$(ms)
psql -X -q -v ON_ERROR_STOP=1 -U postgres -d postgres <<SQL
ALTER DATABASE streamyard_production WITH IS_TEMPLATE true ALLOW_CONNECTIONS false;
CREATE DATABASE streamyard TEMPLATE streamyard_production STRATEGY FILE_COPY OWNER builder;
SQL
t_all=$(ms)
echo "pg_restore_ms=$t_restore template_copy_ms=$((t_all - t_restore)) total_ms=$t_all" | tee /var/lib/postgresql/data/sy-restore.timing >&2
