#!/bin/bash
# mkstate.sh LL-0N: scratch/work/LL-0N = base repo + gold patches of the tickets before it, as a git repo.
set -e
SEQ="$(cd "$(dirname "$0")/../.." && pwd)"
W="${LL_WORK:-/tmp/ll-work}"
T=$1
ORDER="LL-01 LL-02 LL-03 LL-04 LL-05 LL-06 LL-07 LL-08"
rm -rf $W/$T; mkdir -p $W/$T
rsync -a --exclude '* 2*' --exclude '* 2' --exclude __pycache__ --exclude .pytest_cache $SEQ/environment/repo/ $W/$T/
cd $W/$T
git init -q && git add -A && git -c user.name=w -c user.email=w@x commit -qm base
for t in $ORDER; do
  [ "$t" == "$T" ] && break
  git apply --whitespace=nowarn $SEQ/tickets/$t/gold.patch
  git add -A && git -c user.name=w -c user.email=w@x commit -qm $t
done
echo "$W/$T ready ($(git log --oneline | wc -l) commits)"
