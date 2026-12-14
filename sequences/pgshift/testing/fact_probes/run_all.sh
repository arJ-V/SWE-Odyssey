#!/usr/bin/env bash
# Run the pgshift fact probes (SEQUENCE.md "Platform facts", "Probes to run before building") on a
# Docker host, never on a Mac. From the repository root on the build box:
#
#   bash sequences/pgshift/testing/fact_probes/run_all.sh [PROBE ...]     # default: all, in order
#   KEEP=1 bash .../run_all.sh P12                                         # leave the stack up
#   REUSE=1 KEEP=1 bash .../run_all.sh P13                                 # run against a kept stack
#
# Copies this directory to /tmp/$PROJECT, builds and starts stack/compose.yaml: the sequence's own images
# and platform files (project $PROJECT,
# default pgshift-probe), issues fresh random passwords for builder, verifier and probe_admin (held in this
# shell only; set through stdin; PgBouncer's auth file is on its tmpfs), loads the probe schema and
# runs each probe in `main` (Python probes) or on the host (B1, B2: they restart and signal
# services). Output goes to /tmp/$PROJECT/out/<probe>.log as well as stdout.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT="${PROJECT:-pgshift-probe}"   # a second stack can run beside the first under another name
WORK="/tmp/$PROJECT"
mkdir -p "$WORK/out"
rsync -a --delete --exclude out "$HERE/" "$WORK/fact_probes/"
STACK="$WORK/fact_probes/stack"
# The stack runs the sequence's own images and platform files (stack/compose.yaml).
export PGSHIFT_ENV="$(cd "$HERE/../../environment" && pwd)"
mkdir -p "$STACK/initdb-run"
cp "$PGSHIFT_ENV"/platform/initdb/* "$STACK/initdb/99-probe-admin.sql" "$STACK/initdb-run/"
PY=/opt/atlas-grader/bin/python   # the grader venv of the sequence's image (psycopg 3.2.13)
dc() { docker compose -p "$PROJECT" -f "$STACK/compose.yaml" "$@"; }

if [ "${REUSE:-0}" = 1 ]; then
    # a kept stack: read the current passwords back from PgBouncer's tmpfs auth file (memory only)
    auth="$(dc exec -T pgbouncer cat /run/pgbouncer/userlist.txt)" || exit 2
    pw() { printf '%s\n' "$auth" | awk -v u="\"$1\"" '$1 == u { gsub(/"/, "", $2); print $2 }'; }
    PW_BUILDER="$(pw builder)"; PW_VERIFIER="$(pw verifier)"; PW_ADMIN="$(pw probe_admin)"; unset auth
else
    PW_BUILDER="$(openssl rand -hex 16)"; PW_VERIFIER="$(openssl rand -hex 16)"; PW_ADMIN="$(openssl rand -hex 16)"
fi
export PW_BUILDER PW_VERIFIER PW_ADMIN

issue() {  # the identity hook's job (B3): passwords on db, wait for the replica, auth file + HUP
    dc exec -T db psql -q -v ON_ERROR_STOP=1 -U postgres -d crateline <<SQL >/dev/null
ALTER ROLE builder PASSWORD '$PW_BUILDER';
ALTER ROLE verifier PASSWORD '$PW_VERIFIER';
ALTER ROLE probe_admin PASSWORD '$PW_ADMIN';
SQL
    local t0=$SECONDS
    until dc exec -T -e PW_BUILDER main sh -c 'PGPASSWORD=$PW_BUILDER psql -h replica -U builder -d crateline -tAc "select 1"' >/dev/null 2>&1; do
        [ $((SECONDS - t0)) -gt 30 ] && { echo "replica login did not work within 30 s" >&2; return 1; }
        sleep 0.2
    done
    local since; since="$(date -u +%Y-%m-%dT%H:%M:%S)"
    printf '"builder" "%s"\n"verifier" "%s"\n"probe_admin" "%s"\n' "$PW_BUILDER" "$PW_VERIFIER" "$PW_ADMIN" \
        | dc exec -T pgbouncer sh -c 'cat > /run/pgbouncer/userlist.txt'
    dc kill -s HUP pgbouncer >/dev/null 2>&1
    for _ in $(seq 1 50); do
        dc logs --since "$since" pgbouncer 2>&1 | grep -q 'got SIGHUP' && break
        sleep 0.1
    done
}

up() {
    dc up -d --build --wait >/dev/null 2>&1 || { dc ps; dc logs --tail 30; return 1; }
    issue && dc exec -T -e PW_BUILDER -e PW_VERIFIER -e PW_ADMIN main $PY -u /probes/_setup.py
}

run_probe() {
    local p="$1"
    echo "== $p"
    case "$p" in
        B1|B2) PROBE_DC="docker compose -p $PROJECT -f $STACK/compose.yaml" bash "$STACK/../$p.sh" ;;
        *) dc exec -T -e PW_BUILDER -e PW_VERIFIER -e PW_ADMIN main $PY -u "/probes/$p.py" ;;
    esac
}

probes="${*:-PINS B5 P3a P3a_rails P3cd XA P12 P13 P2 P5 P8 P8_psce P1 P4 P6 P7 P9 P10 P11 PUMA B2 B3 B4 B1}"
if [ "${REUSE:-0}" = 1 ]; then
    dc exec -T -e PW_BUILDER -e PW_VERIFIER -e PW_ADMIN main $PY -u /probes/_setup.py || exit 2
else
    up || exit 2
fi
status=0
for p in $probes; do
    run_probe "$p" 2>&1 | tee "$WORK/out/$p.log"
    [ "${PIPESTATUS[0]}" -eq 0 ] || status=1
    # B1 restarts the services: issue identities and reload the schema afterwards
    case "$p" in B1) issue && dc exec -T -e PW_BUILDER -e PW_VERIFIER -e PW_ADMIN main $PY -u /probes/_setup.py ;; esac
done
[ "${KEEP:-0}" = 1 ] || dc down -v --remove-orphans >/dev/null 2>&1
exit $status
