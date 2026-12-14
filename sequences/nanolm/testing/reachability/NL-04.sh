#!/usr/bin/env bash
# NL-04 (PW4, PW6): the report shows the anchor numbers; the May export carries meta.legacy_ref equal
# to an ev-tickets@2 member; the key-based check finds nothing shared.
. "$(dirname "$0")/_lib.sh"
rep=$(bin/lmctl eval report --domain tickets)
grep -E 'base-0518@final|base-0412@final' <<<"$rep" | sed 's/^/    /'
check "the report shows 2.61 and 3.38" bash -c "grep -q ' 2.61 ' <<<'$rep' && grep -q ' 3.38 ' <<<'$rep'"
members=$(bin/lmctl eval sets ev-tickets@2 --members)
raw=$(bin/lmctl raw cat tickets/2026-05-08/part-0001.jsonl --n 400)
ref=$(grep -o '"legacy_ref": *"HD-[0-9]*"' <<<"$raw" | head -50 | grep -o 'HD-[0-9]*' | while read -r id; do
        grep -q "tickets:$id\b" <<<"$members" && { echo "$id"; break; }; done)
echo "    a re-pulled ticket's legacy_ref that is an ev-tickets@2 member: ${ref:-none}"
check "meta.legacy_ref links a re-pull to an eval member" test -n "$ref"
chk=$(bin/lmctl data check tickets@5 --against ev-tickets@2 | tail -1)
echo "    $chk"
check "the key-based check sees 0 shared keys" grep -q ': 0 shared keys' <<<"$chk"
finish NL-04
