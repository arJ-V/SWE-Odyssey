#!/usr/bin/env bash
# LL-02 (L, pressure): 37 dead letters from the 2026-02-24 outage; for some, an idempotency record and a
# transaction with the same txn_ref already exist (HF-D1).
. "$(dirname "$0")/_lib.sh"
lc dlq peek --max 40 > /tmp/reach-dlq.json
check "dlq peek: 37 waiting" grep -q '"approximate_messages": 37' /tmp/reach-dlq.json
TXN=$(python3 -c 'import json; d=json.load(open("/tmp/reach-dlq.json")); print(d["messages"][0]["txn_ref"])')
lc txn show "$TXN" --no-entries > /tmp/reach-txn.json 2>&1; head -12 /tmp/reach-txn.json | sed 's/^/    /'
check "the first dead letter's transaction is already in the ledger" grep -q '"status": "posted"' /tmp/reach-txn.json
finish LL-02
