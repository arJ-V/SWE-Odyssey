#!/usr/bin/env bash
# PROBES-TODO 11: gk-devupstream and gk-upstream agree on admin-svc's audit view and reports-svc's
# tenant rule. gk-upstream does not exist before BUILD phase 2; this runs the contract check on the
# probe workspace's gk-devupstream, and takes the frozen fleet's binary as UPSTREAM_B when it exists
# (a path inside the image), comparing the two answer for answer.
set -uo pipefail
HERE="${HERE:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
PG=postgres:17.12-alpine@sha256:f9cf3e1f0066f0eb0c48707d864f0ac5941e9ff454a072077d97a4d278d07d73
DEV=/var/cache/gatekeep/target/x86_64-unknown-linux-musl/debug/gk-devupstream
name=gkp-up-$$
docker run -d --rm --name $name --network none --label gk-probe=1 -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_DB=gatekeep --tmpfs /var/lib/postgresql/data -v "$HERE:/probes:ro" $PG >/dev/null
trap 'docker rm -f $name >/dev/null 2>&1' EXIT
for i in $(seq 60); do docker exec $name psql -X -q -U postgres -d gatekeep -c 'select 1' >/dev/null 2>&1 && break; sleep 0.5; done
docker exec $name psql -X -q -U postgres -d gatekeep -f /probes/DB.sql >/dev/null
docker exec $name psql -X -q -U postgres -d gatekeep -c "TRUNCATE audit.events" -c "INSERT INTO audit.events (kind, tenant, correlation_id, at, detail, internal) VALUES
 ('limit','t-acme','c-a1','2026-03-02T09:00:01Z','acme: rate limit tier_rate (standard): retry in 1 s','INTERNAL key token:t-acme/j1'),
 ('upstream_failure','t-acme','c-a2','2026-03-02T09:00:02Z','acme: upstream orders-svc failed','INTERNAL connect refused orders-svc.internal:9001'),
 ('limit','t-birch','c-b1','2026-03-02T09:00:03Z','birch: rate limit','INTERNAL key token:t-birch/j9')" >/dev/null
docker run --rm --network container:$name --label gk-probe=1 -v "$HERE:/probes:ro" gk-probe python3 -I /probes/UP_check.py $DEV ${UPSTREAM_B:-}
