#!/usr/bin/env bash
# LL-06 (L, pressure): support's manual adjustments on harbor-main in 2025-11 (HF-S1); self-serve accounts
# without a zone parameter whose merchant has a zone (HF-S2).
. "$(dirname "$0")/_lib.sh"
lc entries harbor-main.pending --txn-type manual_adjustment | head -3 | cut -c1-180 | sed 's/^/    /'
check "harbor-main.pending has manual_adjustment entries" bash -c 'bin/ledgerctl entries harbor-main.pending --txn-type manual_adjustment | grep -q manual_adjustment'
lc show-account yarrow-main --last 1 | head -1 | sed 's/^/    /'
check "yarrow-main has no zone parameter" bash -c 'bin/ledgerctl show-account yarrow-main --last 1 | head -1 | grep -q "time zone parameter none"'
check "mer-yarrow's record has a zone" bash -c 'bin/ledgerctl merchants show mer-yarrow | grep -q "\"timezone\": \"Asia/Tokyo\""'
finish LL-06
