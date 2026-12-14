#!/usr/bin/env bash
# RB-05 (L1): due retries bypass the claim, one component from the sweep (internal/retry). From
# RB-05's start state, with the four dispatchers the ticket asks for: retries that come due while
# dispatching is paused are still sent, with skipped attempt numbers.
. "$(dirname "$0")/_lib.sh"
python3 - <<'PY'
import re, pathlib
p = pathlib.Path("deploy/services.yaml"); s = p.read_text()
s = re.sub(r"(instance: dispatcher\n    replicas: )\d+", r"\g<1>4", s); p.write_text(s)
PY
check "deploy/services.yaml asks for four dispatchers" bash -c 'grep -A1 "instance: dispatcher" deploy/services.yaml | grep -q "replicas: 4"'
start_system
rc mock-receiver script aurora-orders --status 503,503,503,503 >/dev/null
rc emit --tenant t-aurora --type trip.completed --count 2 >/dev/null
wait_for 60 bash -c '[ "$(bin/relayctl deliveries list --endpoint ep-aurora-orders --state scheduled | grep -c dlv_)" -ge 2 ]'
before=$(rc mock-receiver requests aurora-orders | grep -c .)
rc dispatch pause probe >/dev/null
rc clock advance 15s >/dev/null
sleep 5
rc mock-receiver requests aurora-orders | tail -n +$((before + 1)) | tee /tmp/reach-rx.txt | sed 's/^/    /'
got=$(grep -c . /tmp/reach-rx.txt)
echo "  requests that arrived while dispatching was paused: $got"
check "retries are sent while dispatching is paused (outside the claim)" test "$got" -gt 0
rc dispatch resume >/dev/null
finish RB-05
