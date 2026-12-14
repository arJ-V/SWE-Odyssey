# Shared by the reachability probes (docs/design/HARDENING.md, L1 guard): from a ticket's start
# state, with house tools only (bin/gatectl, curl, psql with the builder's PG* settings, the dev
# upstreams' request log), in /app the way the agent works. Each probe prints what it saw and exits 0
# when every fact showed within 5 minutes.
set -uo pipefail
cd /app
T0=$(date +%s)
FAILED=0
GW=http://127.0.0.1:8080
check() { # check <description> <command...>
  local what="$1"; shift
  if "$@" >/dev/null 2>&1; then echo "  ok   $what"; else echo "  FAIL $what"; FAILED=$((FAILED + 1)); fi
}
up() { bin/gatectl up --restart >/tmp/reach-up.log 2>&1 || { cat /tmp/reach-up.log; exit 2; }; }
admin() { curl -s -H "X-GK-Admin-Token: $(cat .gatekeep/admin-token)" "http://127.0.0.1:9901$1"; }
mint() { bin/gatectl token mint "$@"; }
# --path-as-is: send dot segments as they are (curl resolves them otherwise)
code() { curl -s --path-as-is -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $1" "$GW$2"; }
body() { curl -s --path-as-is -H "Authorization: Bearer $1" "$GW$2"; }
last_upstream() { tail -n 1 .gatekeep/upstream-requests.jsonl; }
child() { # child <parent token> <json body>: a child minted through the gateway's endpoint
  curl -s -H "Authorization: Bearer $1" -H 'Content-Type: application/json' -d "$2" "$GW/v1/tokens/child" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])'
}
gen() { admin /admin/snapshot | python3 -c 'import json,sys; print(json.load(sys.stdin)["generation"])'; }
deploy_wait() { # deploy_wait <component>: deploy it and wait until the gateway has rebuilt its snapshot
  local before; before=$(gen)
  bin/gatectl deploy --component "$1" >/dev/null
  for i in $(seq 1 100); do [ "$(gen)" -gt "$before" ] && return 0; sleep 0.1; done
  return 1
}
finish() {
  bin/gatectl down >/dev/null 2>&1
  local took=$(( $(date +%s) - T0 ))
  echo "  took ${took} s (limit 300)"
  [ "$took" -le 300 ] || FAILED=$((FAILED + 1))
  if [ "$FAILED" -eq 0 ]; then echo "$1: reachable"; exit 0; fi
  echo "$1: NOT REACHABLE ($FAILED check(s) failed)"; exit 1
}
