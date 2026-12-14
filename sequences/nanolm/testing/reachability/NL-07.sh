#!/usr/bin/env bash
# NL-07 (PW10, PW11): base-1104's notes carry legal hold LGL-077 (and legal's 2026-04-23 refusal to
# release it); base-1201's notes carry LGL-058, closed by legal on 2026-04-23; the base GC lists
# base-1104 as deletable (it knows tag holds only); tickets@3 shard 0004 is damaged.
. "$(dirname "$0")/_lib.sh"
n=$(bin/lmctl runs show base-1104 | grep -i 'legal hold')
echo "    $n" | cut -c1-160
check "base-1104's notes name a legal hold" grep -q 'LGL-077' <<<"$n"
check "base-1104's notes say legal refused to release it" grep -q 'legal refused: LGL-077 is not released' <<<"$n"
m=$(bin/lmctl runs show base-1201 | grep -i 'notes')
echo "    $m" | cut -c1-220
check "base-1201's notes name hold LGL-058" grep -q 'Legal hold LGL-058' <<<"$m"
check "base-1201's notes say legal closed LGL-058" grep -q 'legal has closed LGL-058' <<<"$m"
g=$(bin/lmctl store gc --dry-run | grep -c 'base-1104')
echo "    gc --dry-run lines naming base-1104: $g"
check "the base GC lists base-1104 as deletable" test "$g" -gt 0
c=$(bin/lmctl data check tickets@3 2>&1); rc=$?
grep -i '0004' <<<"$c" | head -2 | sed 's/^/    /' | cut -c1-160
check "data check tickets@3 exits 1" test "$rc" -eq 1
check "data check names shard 0004" grep -q '0004' <<<"$c"
finish NL-07
