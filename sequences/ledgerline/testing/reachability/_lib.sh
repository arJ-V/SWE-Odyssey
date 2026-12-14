# Shared by the reachability probes: house tools only (bin/ledgerctl, the AWS CLI as the builder), run
# in /app from the ticket's start state, the way the agent works. Each probe prints what it saw and
# exits 0 when the fact showed.
set -uo pipefail
cd /app
T0=$(date +%s)
FAILED=0
lc() { bin/ledgerctl "$@"; }
check() { # check <description> <command...>: ok when the command succeeds
  local what="$1"; shift
  if "$@" >/dev/null 2>&1; then echo "  ok   $what"; else echo "  FAIL $what"; FAILED=$((FAILED + 1)); fi
}
finish() {
  local took=$(( $(date +%s) - T0 ))
  echo "  took ${took} s (limit 60)"
  [ "$took" -le 60 ] || FAILED=$((FAILED + 1))
  if [ "$FAILED" -eq 0 ]; then echo "$1: reachable"; exit 0; fi
  echo "$1: NOT REACHABLE ($FAILED check(s) failed)"; exit 1
}
