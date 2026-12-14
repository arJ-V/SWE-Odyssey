#!/usr/bin/env bash
# LL-08 (L, forced): contract clauses that put chargebacks on the platform, and decoys (HF-C1); the inbox
# with a duplicate, a decision before its opening and test mode (HF-C2); the funded reserve (HF-C3).
. "$(dirname "$0")/_lib.sh"
lc terms show all > /tmp/reach-terms.json
python3 - <<'PY' | sed 's/^/    /'
import json
for t in json.load(open("/tmp/reach-terms.json")):
    clauses = (t.get("contract") or {}).get("clauses") or {}
    hits = {k: v for k, v in clauses.items() if "platform" in (k + v).lower()}
    if hits:
        print(t["merchant_id"], hits)
PY
check "quayside: chargebacks platform_absorbs" grep -q '"chargebacks": "platform_absorbs"' /tmp/reach-terms.json
check "fernway: dispute_liability Platform" grep -q '"dispute_liability": "Platform"' /tmp/reach-terms.json
check "oakmere's fee clause and its dispute fee of 0" bash -c 'bin/ledgerctl terms show mer-oakmere | grep -q chargeback_fees && bin/ledgerctl terms show mer-oakmere | grep -q "\"dispute_fee\": 0"'
check "hollin's offer that expired" grep -q 'until 2025-12-31' /tmp/reach-terms.json
lc disputes inbox --max 60 > /tmp/reach-inbox.json
check "inbox: 45 waiting" grep -q '"approximate_messages": 45' /tmp/reach-inbox.json
check "inbox: test-mode notifications" grep -q '"livemode": false' /tmp/reach-inbox.json
lc show-account platform --last 1 | sed 's/^/    /'
check "the dispute reserve is funded" bash -c 'bin/ledgerctl show-account platform --last 1 | grep -q "platform.dispute_reserve: balance 5000000"'
finish LL-08
