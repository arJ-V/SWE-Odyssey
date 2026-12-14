#!/usr/bin/env bash
# NL-08 (PW13): the three takedowns show matches 1, 0, 0; the URL in TD-0063 is one raw page's
# meta.url; HD-5121's re-pull in tickets@5 carries it as meta.legacy_ref; chat-0603's lineage reads wiki@3.
. "$(dirname "$0")/_lib.sh"
l=$(bin/lmctl takedowns list)
sed 's/^/    /' <<<"$l" | cut -c1-160
m=$(awk '/^TD-006[123]/ {print $5}' <<<"$l" | tr '\n' ' ')
check "takedowns list shows matched 1 0 0" test "$m" = "1 0 0 "
u=$(bin/lmctl raw grep wiki/2026-04-28 '^https://wiki.lark.internal/eng/billing/refund-exceptions$' --field meta.url)
echo "    $u" | cut -c1-160
check "one raw page carries TD-0063's URL (pg-88213)" bash -c "[ \$(grep -c . <<<'$u') -eq 1 ] && grep -q 'pg-88213' <<<'$u'"
h=$(bin/lmctl raw grep tickets/2026-05-08 '^HD-5121$' --field meta.legacy_ref)
echo "    $h" | cut -c1-160
check "a re-pulled ticket carries legacy_ref HD-5121 (SUP-12135)" grep -q 'SUP-12135' <<<"$h"
g=$(bin/lmctl ckpt lineage chat-0603 | grep '^sets:')
echo "    $g"
check "chat-0603's lineage reads wiki@3" grep -q 'wiki@3' <<<"$g"
finish NL-08
