#!/bin/bash
# kbdiff.sh LL-0N: what each known-bad changes relative to the gold (file names and +/- lines). Needs $LL_WORK/LL-0N.
SEQ="$(cd "$(dirname "$0")/../.." && pwd)"; W="${LL_WORK:-/tmp/ll-work}"; T=$1
cd $W/$T; git reset -q --hard; git clean -qfd; S=$(git rev-parse HEAD)
git apply --whitespace=nowarn $SEQ/tickets/$T/gold.patch && git add -A && G=$(git write-tree)
for p in $SEQ/tickets/$T/known_bad/*.patch; do
  git reset -q --hard $S; git clean -qfd; git apply --whitespace=nowarn $p && git add -A && K=$(git write-tree)
  echo "== $(basename $p .patch): $(git diff --shortstat $G $K)"; git diff --stat=120 $G $K | sed '$d' | head -8
done
git reset -q --hard $S; git clean -qfd
