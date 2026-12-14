#!/usr/bin/env bash
# MV-07 (L, forced moderate): t-cirrus's contract keeps deleted assets restorable for 30 days; the
# decoys at t-elmwood and t-glint (HF-D1).
. "$(dirname "$0")/_lib.sh"
for t in t-cirrus t-elmwood t-glint; do mv tenants show $t | grep -E '"(deleted_assets|deleted_assets_report|support_response)"' | sed "s/^/    $t /"; done
check "t-cirrus: deleted_assets restorable for 30 days" bash -c 'bin/mvctl tenants show t-cirrus | grep -q "\"deleted_assets\": \"restorable for 30 days\""'
check "t-elmwood's and t-glint's clauses" bash -c 'bin/mvctl tenants show t-elmwood | grep -q deleted_assets_report && bin/mvctl tenants show t-glint | grep -q support_response'
check "the contract readings are in the repository (MV-05's gold)" test -f common/contracts.py
finish MV-07
