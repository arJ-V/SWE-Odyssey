#!/usr/bin/env bash
# LL-03 (L, forced): back-office captures before 2025-08 keep finance's reference as ext_ref (origin: sync),
# the later ones as reference (HF-L1); ll-support-role's hand-made write policy (HF-I1).
. "$(dirname "$0")/_lib.sh"
check "the repository names no first-release attribute" bash -c '! grep -rIqwE "ext_ref|origin" --include=*.py .'
lc txn find --account harbor-main --since 2025-04-01 --until 2025-07-31 --type capture > /tmp/reach-txn.txt
grep -m2 ext_ref /tmp/reach-txn.txt | cut -c1-200 | sed 's/^/    /'
check "txn find shows first-release captures with ext_ref and origin sync" bash -c 'grep -q "\"ext_ref\": \"FIN-2025-" /tmp/reach-txn.txt && grep -q "\"origin\": \"sync\"" /tmp/reach-txn.txt'
lc txn find --account harbor-main --since 2025-09-01 --type capture | grep -m1 '"source": "backoffice"' | cut -c1-200 | sed 's/^/    /'
check "later back-office captures carry source and reference" bash -c 'bin/ledgerctl txn find --account harbor-main --since 2025-09-01 --type capture | grep -q "\"reference\": \"FIN-2025-"'
aws iam list-role-policies --role-name ll-support-role | sed 's/^/    /'
check "ll-support-role has the inline policy breakglass-ledger-write" bash -c 'aws iam list-role-policies --role-name ll-support-role | grep -q breakglass-ledger-write'
finish LL-03
