#!/bin/sh
# Build production into OUT (run as the postgres account in the image's `production` stage):
# a scratch Postgres 16 and a scratch blob store in generator mode, then build.py drives the base
# repository through the history, then the registry is dumped (without the scratch clock) and the
# store snapshotted as the seed.
#
#   sh build.sh OUT
set -eu
OUT=$1
W=$(mktemp -d /tmp/nlgen.XXXXXX)
initdb -D "$W/pg" -U postgres --auth=trust >/dev/null
pg_ctl -D "$W/pg" -l "$W/pg.log" -w \
    -o "-c listen_addresses='' -k $W -c fsync=off -c synchronous_commit=off -c full_page_writes=off" start >/dev/null
export PGHOST="$W" PGPORT=5432
psql -X -q -v ON_ERROR_STOP=1 -U postgres -d postgres <<'SQL'
CREATE ROLE builder LOGIN CREATEDB;
CREATE ROLE platform NOLOGIN;
CREATE ROLE ops LOGIN SUPERUSER;
CREATE DATABASE nanolm OWNER builder;
SQL
# The scratch platform clock: build.py moves it through the history.
psql -X -q -v ON_ERROR_STOP=1 -U postgres -d nanolm <<'SQL'
CREATE SCHEMA platform AUTHORIZATION platform;
CREATE TABLE platform.clock (t timestamptz NOT NULL);
INSERT INTO platform.clock VALUES ('2025-09-01T00:00:00Z');
CREATE FUNCTION platform.now() RETURNS timestamptz LANGUAGE sql STABLE AS 'SELECT t FROM platform.clock';
GRANT USAGE ON SCHEMA platform TO PUBLIC;
GRANT SELECT ON platform.clock TO PUBLIC;
SQL
SECRET=$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')
mkdir -p "$W/blob"
BLOBSTORE_ADMIN_KEY="generator:$SECRET" blobstore serve --generator --data "$W/blob" --keys "" \
    --data-budget 4294967296 --listen 127.0.0.1:9100 --epoch 2025-09-01T00:00:00.000Z > "$W/blob.log" 2>&1 &
BLOB=$!
trap 'kill $BLOB 2>/dev/null || true; pg_ctl -D "$W/pg" -m fast stop >/dev/null 2>&1 || true' EXIT
/opt/nanolm-venv/bin/python - <<'PY'
import time, urllib.request
for _ in range(200):
    try:
        urllib.request.urlopen("http://127.0.0.1:9100/_blob/ready", timeout=1)
        break
    except OSError:
        time.sleep(0.05)
PY
started=$(date +%s)
PGUSER=builder PGDATABASE=nanolm OPS_USER=ops NANOLM_CREDENTIALS=/nonexistent \
AWS_ACCESS_KEY_ID=generator AWS_SECRET_ACCESS_KEY="$SECRET" AWS_ENDPOINT_URL_S3=http://127.0.0.1:9100 \
NANOLM_BUCKET=nanolm NANOLM_REPO=/src/repo \
    /opt/nanolm-venv/bin/python /src/production/build.py --out "$OUT"
pg_dump -Fc --exclude-schema=platform --no-owner --no-privileges -U postgres -d nanolm -f "$OUT/30-production.dump"
echo "production: built in $(( $(date +%s) - started ))s; dump $(du -h "$OUT/30-production.dump" | cut -f1), seed $(du -sh "$OUT/blob-seed" | cut -f1)"
