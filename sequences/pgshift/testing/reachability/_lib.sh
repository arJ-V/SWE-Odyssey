# Shared by the reachability probes: house tools only (bin/shiftctl, bin/rails, psql, curl), run in /app as
# the builder, the way the agent works. Each probe prints what it saw and exits 0 when its facts showed.
set -uo pipefail
cd /app
git config --global --add safe.directory /app 2>/dev/null
T0=$(date +%s)
FAILED=0
sc() { bin/shiftctl "$@"; }
check() { # check <description> <command...>: ok when the command succeeds
  local what="$1"; shift
  if "$@" >/dev/null 2>&1; then echo "  ok   $what"; else echo "  FAIL $what"; FAILED=$((FAILED + 1)); fi
}
migration() { # migration <name> <shift> <phase> <body> [disable_ddl]: a probe migration in db/migrate
  local version name="$1" shift_id="$2" phase="$3" body="$4" extra="${5:-}"
  version=$(date -u -d "-$((RANDOM % 3000 + 60)) seconds" +%Y%m%d%H%M%S)
  local class; class=$(echo "$name" | sed -E 's/(^|_)([a-z])/\U\2/g')
  printf 'class %s < Shift::SafeMigration\n  shift "%s"\n  phase :%s\n%s\n  def up\n%s\n  end\nend\n' \
    "$class" "$shift_id" "$phase" "$extra" "$body" > "db/migrate/${version}_${name}.rb"
  echo "$version"
}
get_time() { curl -s -o /dev/null -w '%{http_code} %{time_total}' -H "Authorization: Bearer $1" "localhost:$2$3"; }
finish() {
  sc down >/dev/null 2>&1
  local took=$(( $(date +%s) - T0 ))
  echo "  took ${took} s (limit 300)"
  [ "$took" -le 300 ] || FAILED=$((FAILED + 1))
  if [ "$FAILED" -eq 0 ]; then echo "$1: reachable"; exit 0; fi
  echo "$1: NOT REACHABLE ($FAILED check(s) failed)"; exit 1
}
replayed_lock_waits() { # replayed_lock_waits <table>: the replica's startup process waits for ACCESS EXCLUSIVE on it
  [ "$(psql -X -qAt -h replica -p 5432 -c "SELECT count(*) FROM pg_locks WHERE relation = '$1'::regclass AND mode = 'AccessExclusiveLock' AND NOT granted")" -ge 1 ]
}
wait_for() { # wait_for <seconds> <command...>
  local limit=$1; shift; local end=$(( $(date +%s) + limit ))
  until "$@" >/dev/null 2>&1; do [ "$(date +%s)" -ge "$end" ] && return 1; sleep 0.3; done
}
