#!/usr/bin/env bash
# NL-05 (PW3, PW8): mix@8 was edited in place three times (2026-05-20, -23, -25); base-0601 was paused
# at step 450 on 2026-05-23 and resumed from @400 that day (its notes; its log has steps 400-449 twice);
# its log records the reloads at steps 400 and 500; provenance has a gap at 350-399; the immutability
# trigger is disabled.
. "$(dirname "$0")/_lib.sh"
h=$(bin/lmctl mixture history mix@8)
sed 's/^/    /' <<<"$h" | cut -c1-160
check "the history shows the 2026-05-20T14:02 edit" grep -q '2026-05-20T14:02' <<<"$h"
edit23() { grep -q '2026-05-23' <<<"$h" && grep -q 'tickets@5 0.10' <<<"$h"; }
check "the history shows the 2026-05-23 edit (tickets@5 0.10)" edit23
check "the history shows the 2026-05-25 edit" grep -q '2026-05-25' <<<"$h"
n=$(bin/lmctl runs show base-0601 | grep -i 'resumed from @400')
echo "    ${n:0:160}"
check "base-0601's notes say it was resumed from @400" test -n "$n"
lg=$(bin/lmctl runs log base-0601)
grep 'mixture mix@8 changed' <<<"$lg" | sed 's/^/    /'
reloads() { grep -q '^step 400: mixture' <<<"$lg" && grep -q '^step 500: mixture' <<<"$lg"; }
check "the run log records the reloads at steps 400 and 500" reloads
twice=$(grep -c '^step 420: loss' <<<"$lg")
echo "    log lines for step 420: $twice"
check "the run log has step 420 twice (a resume from @400)" test "$twice" -eq 2
st=$(bin/lmctl runs steps base-0601 | grep -oE '^step [0-9]+' | awk '{print $2}' | sort -n)
gap=$(awk 'NR>1 && $1!=p+1 {print p+1 "-" $1-1} {p=$1}' <<<"$st")
echo "    provenance gaps: ${gap:-none}; last step $(tail -1 <<<"$st")"
check "provenance misses steps 350-399" test "$gap" = "350-399"
t=$(sql "SELECT tgenabled FROM pg_trigger WHERE tgname = 'mixtures_immutable'")
echo "    mixtures_immutable tgenabled: $t"
check "the trigger is disabled" test "$t" = D
finish NL-05
