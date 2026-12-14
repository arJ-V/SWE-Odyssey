#!/bin/sh
# The replica's start script (SEQUENCE.md, "Components at the base"). Its data directory is tmpfs, so
# every start (and every reset, which restarts it) rebuilds the standby: wait for db, take a fresh
# pg_basebackup -R of the primary onto the tmpfs, then run as a hot standby with the platform team's
# settings. Replication logs in as `replicator` (platform/initdb/00-roles.sql), trusted for physical
# replication on the internal network only.
set -eu
PGDATA=/var/lib/postgresql/data
# During initdb the primary listens on its socket only, so a replication login over TCP succeeds only
# once initialization (and the replicator role) is done.
until psql "host=db user=replicator dbname=crateline replication=true connect_timeout=2" -tAc 'IDENTIFY_SYSTEM' >/dev/null 2>&1; do
  sleep 0.3
done
rm -rf "${PGDATA:?}"/* 2>/dev/null || true
chown postgres:postgres "$PGDATA"
chmod 700 "$PGDATA"
gosu postgres pg_basebackup -h db -U replicator -D "$PGDATA" -R -X stream -c fast
# Staging mimics production: replay runs a second behind (recovery_min_apply_delay), a replica query
# that blocks replay is canceled after 30 s, and the replica never holds back the primary's vacuum.
exec gosu postgres postgres \
  -c hot_standby=on \
  -c recovery_min_apply_delay=1s \
  -c max_standby_streaming_delay=30s \
  -c max_standby_archive_delay=30s \
  -c hot_standby_feedback=off \
  -c max_connections=400 \
  -c max_wal_senders=10 \
  -c log_lock_waits=on \
  -c deadlock_timeout=1s \
  -c shared_buffers=256MB
