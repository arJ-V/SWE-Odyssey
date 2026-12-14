#!/usr/bin/env bash
# B2: the PgBouncer image (ghcr.io/cloudnative-pg/pgbouncer:1.24.1 by digest) has a POSIX shell,
# runs as a user that can read its tmpfs auth file, logs a line on SIGHUP that --wait-log can match,
# and can run a TCP readiness check on 6432. The auth file is rewritten through stdin (as
# `odyssey-service write` would), HUP is sent, and a login through PgBouncer is checked. Run on the
# Docker host by run_all.sh with the identities' passwords exported.
set -uo pipefail
dc() { $PROBE_DC "$@"; }
fail=0
check() { if [ "$1" = 0 ]; then echo "  ok   $2"; else echo "  FAIL $2"; fail=$((fail + 1)); fi; }
id_out="$(dc exec -T pgbouncer sh -c 'id; ls -l /bin/sh; stat -c "%U:%G %a" /run/pgbouncer /run/pgbouncer/userlist.txt')"
echo "  ..   $(echo "$id_out" | tr '\n' ';')"
echo "$id_out" | grep -q 'uid=998(pgbouncer)'; check $? "runs as pgbouncer (uid 998), with /bin/sh (dash) and bash"
echo "$id_out" | grep -q '^pgbouncer:pgbouncer 700'; check $? "the tmpfs /run/pgbouncer is pgbouncer's, mode 0700"
since="$(date -u +%Y-%m-%dT%H:%M:%S.%NZ)"
printf '"builder" "%s"\n"verifier" "%s"\n"probe_admin" "%s"\n' "$PW_BUILDER" "$PW_VERIFIER" "$PW_ADMIN" \
    | dc exec -T pgbouncer sh -c 'cat > /run/pgbouncer/userlist.txt.new && mv /run/pgbouncer/userlist.txt.new /run/pgbouncer/userlist.txt'
check $? "the auth file is written on the tmpfs through stdin"
dc kill -s HUP pgbouncer >/dev/null 2>&1
sleep 1
line="$(dc logs --since "$since" pgbouncer 2>&1 | grep -i 'sighup' | head -1)"
echo "  ..   log after HUP: ${line#*| }"
echo "$line" | grep -q 'got SIGHUP, re-reading config'; check $? "SIGHUP logs 'got SIGHUP, re-reading config'"
dc exec -T pgbouncer bash -c 'exec 3<>/dev/tcp/127.0.0.1/6432' ; check $? "TCP readiness check with the image's bash (/dev/tcp)"
dc exec -T pgbouncer sh -c 'command -v timeout perl bash >/dev/null' ; check $? "timeout, perl and bash are in the image (no nc, psql, pg_isready, python)"
dc exec -T -e PW_BUILDER main sh -c 'PGPASSWORD=$PW_BUILDER psql -h pgbouncer -p 6432 -U builder -d crateline_tx -tAc "select 1"' | grep -qx 1
check $? "a login through PgBouncer works after the reload"
if [ $fail = 0 ]; then echo "B2: holds"; else echo "B2: DOES NOT HOLD ($fail check(s) failed)"; exit 1; fi
