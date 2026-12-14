#!/usr/bin/env bash
# RB-03 (L, v3): from RB-03's start state, with house tools only, the production facts behind the
# incident show: the live claim mode (batch), the tenants without a quota row and the plan scale
# that exists only on the system, t-cobalt's weight raised to 60 for its import after its contract
# set it to 4, and t-aurora's contracted 6 (`relayctl quotas list`, `relayctl quotas history`).
. "$(dirname "$0")/_lib.sh"
# (The code and the schema name both claim modes; what the repository must not say is which one runs.)
check "the repository names no production tenant and no plan scale" \
  bash -c '! grep -rIqE "t-cobalt|t-gale|\bscale\b" --exclude-dir=gen --exclude-dir=build .'
start_system
rc dispatch status | tee /tmp/reach-status.txt | sed 's/^/    /'
check "dispatch status shows the live claim mode: batch" grep -q "claim mode: batch" /tmp/reach-status.txt
rc plans list | sed 's/^/    /'
check "plans list shows plan scale, weight 4" bash -c 'bin/relayctl plans list | grep -qE "^scale +weight 4"'
rc quotas list | grep -E "no quota row|\(" | sed 's/^/    /'
check "quotas list shows t-gale on scale without a quota row" bash -c 'bin/relayctl quotas list | grep -qE "^t-gale +scale +no quota row"'
check "quotas list shows t-cobalt at weight 60 for its import" bash -c 'bin/relayctl quotas list | grep -qE "^t-cobalt .*weight 60.*import catch-up"'
check "quotas list shows t-aurora's contracted weight 6" bash -c 'bin/relayctl quotas list | grep -qE "^t-aurora .*weight 6.*contract"'
rc quotas history t-cobalt | sed 's/^/    /'
check "quotas history shows t-cobalt's contracted weight 4 before the raise" bash -c 'bin/relayctl quotas history t-cobalt | grep -q "\"weight\": 4"'
finish RB-03
