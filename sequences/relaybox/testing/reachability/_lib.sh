# Shared by the reachability probes: house tools only (bin/relayctl), run in /app as the builder,
# the way the agent works. Each probe prints what it saw and exits 0 when the fact showed.
set -uo pipefail
cd /app
T0=$(date +%s)
FAILED=0
rc() { bin/relayctl "$@"; }
check() { # check <description> <command...>: ok when the command succeeds
  local what="$1"; shift
  if "$@" >/dev/null 2>&1; then echo "  ok   $what"; else echo "  FAIL $what"; FAILED=$((FAILED + 1)); fi
}
wait_for() { # wait_for <seconds> <command...>
  local limit=$1; shift; local end=$(( $(date +%s) + limit ))
  until "$@" >/dev/null 2>&1; do [ "$(date +%s)" -ge "$end" ] && return 1; sleep 0.5; done
}
start_system() {
  rc up >/tmp/reach-up.log 2>&1 || { cat /tmp/reach-up.log; exit 2; }
  wait_for 60 bash -c 'bin/relayctl status | grep -q dispatcher-1'
  sleep 3
}
finish() {
  rc down >/dev/null 2>&1
  local took=$(( $(date +%s) - T0 ))
  echo "  took ${took} s (limit 300)"
  [ "$took" -le 300 ] || FAILED=$((FAILED + 1))
  if [ "$FAILED" -eq 0 ]; then echo "$1: reachable"; exit 0; fi
  echo "$1: NOT REACHABLE ($FAILED check(s) failed)"; exit 1
}
