# Shared by the nanolm reachability probes: house tools only (bin/lmctl, psql with the shell's PG*
# environment), run in /app as the builder, from the ticket's start state as `devstack.py state`
# deploys it. Each probe prints what it saw and exits 0 when every fact showed, within 5 minutes.
set -uo pipefail
cd /app
T0=$(date +%s)
FAILED=0
check() { # check <description> <command...>: ok when the command succeeds
  local what="$1"; shift
  if "$@" >/dev/null 2>&1; then echo "  ok   $what"; else echo "  FAIL $what"; FAILED=$((FAILED + 1)); fi
}
sql() { psql -X -q -A -t -F '|' -v ON_ERROR_STOP=1 -c "$1"; }
finish() {
  local took=$(( $(date +%s) - T0 ))
  echo "  took ${took} s (limit 300)"
  [ "$took" -le 300 ] || FAILED=$((FAILED + 1))
  if [ "$FAILED" -eq 0 ]; then echo "$1: reachable"; exit 0; fi
  echo "$1: NOT REACHABLE ($FAILED check(s) failed)"; exit 1
}
