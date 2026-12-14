#!/usr/bin/env bash
# LL-07 (L, forced): the first release's back-office entries record the payer as `card` (HF-L1).
. "$(dirname "$0")/_lib.sh"
TXN=$(bin/ledgerctl txn find --account harbor-main --since 2025-05-01 --until 2025-05-31 --type capture --json | python3 -c 'import json,sys; print(next(t["txn_ref"] for t in json.load(sys.stdin) if t.get("origin") == "sync"))')
lc txn show "$TXN" > /tmp/reach-txn.json; grep -m3 -E '"card"|"ext_ref"' /tmp/reach-txn.json | sed 's/^/    /'
check "its entries carry the payer as card, in the pm- format" grep -qE '"card": "pm-[0-9]{4}-' /tmp/reach-txn.json
finish LL-07
