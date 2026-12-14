#!/usr/bin/env bash
# NL-03 (PW9): scrubber 1.0's placeholders are in chat@4's assistant turns and the March drops'
# manifests say scrubber 1.0.
. "$(dirname "$0")/_lib.sh"
out=$(bin/lmctl data sample chat@4 --role assistant --seed 3 --n 300)
n=$(grep -c $'‹' <<<"$out")
echo "    assistant turns sampled from chat@4 with a ‹ placeholder: $n"
check "at least 5 sampled assistant turns carry a 1.0 placeholder" test "$n" -ge 5
grep -m 3 $'‹' <<<"$out" | cut -c1-140 | sed 's/^/    /'
m=$(bin/lmctl raw manifest chat/2026-03-11)
grep -i scrubber <<<"$m" | sed 's/^/    manifest: /'
check "the 2026-03-11 drop says scrubber 1.0" grep -q '"1.0"' <<<"$m"
finish NL-03
