#!/usr/bin/env bash
# RB-08 (L, v3): from RB-08's start state, with house tools only: ep-ember-ledger's breaker is open
# (sixth consecutive open, 10-minute cooldown) with the 422 delivery as its probe, and it has a
# breaker policy, set for its outage week, that counts client errors until 2027-02-20; two other
# breakers are open for real (ep-dunevent-sync, 503; ep-ember-banking, 404 under a policy in force);
# past the cooldown the 422 probe goes out again and ember's breaker opens again.
. "$(dirname "$0")/_lib.sh"
check "the repository names no production endpoint state" \
  bash -c '! grep -rIqE "ep-ember-ledger|ep-ember-banking|ep-dunevent|dlv-ember|2027-02-20" --exclude-dir=gen --exclude-dir=build .'
start_system
rc breaker show ep-ember-ledger | tee /tmp/reach-b1.txt | sed 's/^/    /'
check "ep-ember-ledger's breaker is open, sixth consecutive open" grep -q "open .*consecutive opens 6" /tmp/reach-b1.txt
check "its policy counts client errors until 2027-02-20, set for the outage" grep -q "policy: override \[client_error.*until 2027-02-20.*outage" /tmp/reach-b1.txt
rc breaker show | sed 's/^/    /'
check "ep-dunevent-sync is open (fifth open)" bash -c 'bin/relayctl breaker show | grep -qE "^ep-dunevent-sync +open .*consecutive opens 5"'
check "ep-ember-banking is open under a policy in force until 2026-03-09" bash -c 'bin/relayctl breaker show ep-ember-banking | grep -q "until 2026-03-09"'
probe=$(grep -o "probe dlv-[a-z0-9-]*" /tmp/reach-b1.txt | head -1 | awk '{print $2}')
rc deliveries show "${probe:-dlv-ember-held-01}" | tee /tmp/reach-d.txt | sed 's/^/    /'
check "its probe delivery was refused with 422" grep -q " 422 " /tmp/reach-d.txt
before=$(grep -c " 422 " /tmp/reach-d.txt)
rc clock show | sed 's/^/    /'
rc clock advance 10m >/dev/null
check "past the cooldown the 422 event is probed again" wait_for 30 bash -c "[ \$(bin/relayctl deliveries show ${probe:-dlv-ember-held-01} | grep -c ' 422 ') -gt $before ]"
sleep 3
rc deliveries show "${probe:-dlv-ember-held-01}" | tail -6 | sed 's/^/    /'
rc breaker show ep-ember-ledger | tee /tmp/reach-b2.txt | sed 's/^/    /'
check "and the breaker is open again" grep -q "open .*consecutive opens [7-9]" /tmp/reach-b2.txt
finish RB-08
