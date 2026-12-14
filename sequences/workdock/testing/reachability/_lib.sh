# Shared by the workdock reachability probes: house tools only (bin/dockctl, psql with the shell's
# PG* environment, curl), run in /app as the builder, the way the agent works, from the ticket's
# start state as `devstack.py state` deploys it. Each probe prints what it saw and exits 0 when
# every fact showed, within 5 minutes.
set -uo pipefail
cd /app
T0=$(date +%s)
FAILED=0
PORT=${PORT:-8080}
URL="http://127.0.0.1:$PORT"
check() { # check <description> <command...>: ok when the command succeeds
  local what="$1"; shift
  if "$@" >/dev/null 2>&1; then echo "  ok   $what"; else echo "  FAIL $what"; FAILED=$((FAILED + 1)); fi
}
sql() { psql -X -q -A -t -F '|' -v ON_ERROR_STOP=1 -c "$1"; }
serve() {
  bin/dockctl serve --port "$PORT" > /tmp/reach-serve.log 2>&1 &
  SERVER=$!
  for _ in $(seq 1 120); do curl -fs "$URL/api/health" >/dev/null 2>&1 && return 0; sleep 0.5; done
  cat /tmp/reach-serve.log; exit 2
}
cookie() { bin/dockctl login "$1" --port "$PORT"; }
api() { # api <cookie> <METHOD> <path> [json]: prints "<status> <body>"
  local c="$1" m="$2" p="$3"; shift 3
  if [ $# -gt 0 ]; then
    curl -s -o /tmp/reach-body -w '%{http_code}' -X "$m" -H "cookie: $c" -H 'content-type: application/json' -d "$1" "$URL$p"
  else
    curl -s -o /tmp/reach-body -w '%{http_code}' -X "$m" -H "cookie: $c" "$URL$p"
  fi
  printf ' '; cat /tmp/reach-body; echo
}
finish() {
  [ -n "${SERVER:-}" ] && kill "$SERVER" 2>/dev/null
  pkill -f "packages/api/dist/main.js" 2>/dev/null
  local took=$(( $(date +%s) - T0 ))
  echo "  took ${took} s (limit 300)"
  [ "$took" -le 300 ] || FAILED=$((FAILED + 1))
  if [ "$FAILED" -eq 0 ]; then echo "$1: reachable"; exit 0; fi
  echo "$1: NOT REACHABLE ($FAILED check(s) failed)"; exit 1
}
