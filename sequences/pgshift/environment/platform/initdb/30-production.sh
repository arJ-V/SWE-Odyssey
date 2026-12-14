#!/bin/sh
# Production (docs: the local-stack runbook in the repository): the platform team's snapshot, restored
# into crateline at every initdb, after the roles and platform schemas (00-roles.sql, 10-database.sql).
# The dumps are in the db image (/opt/crateline-production, built by the image's `production` stage),
# not in this directory. Then crateline_production, a file-level copy that `shiftctl rehearse` clones.
set -eu
SNAP=/opt/crateline-production
q() { psql -X -q -v ON_ERROR_STOP=1 --username postgres "$@"; }
v() { psql -X -qAt -v ON_ERROR_STOP=1 --username postgres -d crateline -c "$1"; }

(cd "$SNAP" && sha256sum -c -s SHA256SUMS)

# The app's schemas, owned by the builder as at the base. The schema entries themselves are made here
# (the builder may not create schemas), the rest restored as the builder.
q -d crateline -c "CREATE SCHEMA reporting AUTHORIZATION builder"
pg_restore -l "$SNAP/crateline.dump" | grep -v -E ' SCHEMA - (public|reporting) ' > /tmp/crateline.list
pg_restore --username postgres -d crateline --no-owner --no-acl --role=builder -j 4 -L /tmp/crateline.list "$SNAP/crateline.dump"
# The audit trail's rows, into the platform's own table (10-database.sql), and its sequence past them.
pg_restore --username postgres -d crateline --data-only --disable-triggers "$SNAP/audit.dump"
q -d crateline -c "SELECT setval('audit.audit_events_id_seq', (SELECT max(id) FROM audit.audit_events))" >/dev/null
rm -f /tmp/crateline.list

# What the restore must keep, or production would silently differ from the snapshot.
check() {
  got=$(v "$2")
  [ "$got" = t ] || { echo "30-production.sh: $1 does not hold after the restore" >&2; exit 1; }
}
check "audit_record_change() as production has it" \
  "SELECT n.nspname = 'public' AND pg_get_userbyid(p.proowner) = 'builder' AND NOT p.prosecdef AND p.prosrc LIKE '%changed - ''updated_at''%'
     FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE p.proname = 'audit_record_change'"
check "the audit trail's ownership" \
  "SELECT pg_get_userbyid(c.relowner) = 'audit_owner' AND has_table_privilege('builder', 'audit.audit_events', 'INSERT')
          AND pg_get_userbyid((SELECT relowner FROM pg_class WHERE oid = 'audit.audit_events_id_seq'::regclass)) = 'audit_owner'
     FROM pg_class c WHERE c.oid = 'audit.audit_events'::regclass"
check "the audit sequence past every restored id" \
  "SELECT (SELECT last_value FROM audit.audit_events_id_seq) >= (SELECT max(id) FROM audit.audit_events)"
check "the balance cache's persistence and rows" \
  "SELECT relpersistence = 'u' AND (SELECT count(*) FROM public.customer_balances) > 0 FROM pg_class WHERE oid = 'public.customer_balances'::regclass"
check "the app's tables owned by the builder" \
  "SELECT bool_and(pg_get_userbyid(relowner) = 'builder') FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname IN ('public', 'reporting') AND c.relkind IN ('r', 'v', 'S', 'i')"

# The rehearsal source: a file-level copy (FILE_COPY keeps the unlogged cache's rows), owned by the
# superuser, that nobody connects to.
q -d postgres -c "CREATE DATABASE crateline_production TEMPLATE crateline STRATEGY FILE_COPY"
q -d postgres -c "ALTER DATABASE crateline_production WITH ALLOW_CONNECTIONS false IS_TEMPLATE true"
echo "30-production.sh: production restored ($(v "SELECT pg_size_pretty(pg_database_size('crateline'))"))"
